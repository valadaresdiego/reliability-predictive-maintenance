"""Regressor de RUL sequencial (LSTM) em PyTorch.

Expoe `fit`/`predict` sobre arrays 3-D (n, timesteps, n_features), para que o
fluxo de treino trate esta familia com a mesma interface das tabulares e as
metricas continuem comparaveis.

Nao usa `torch.nn.Module` diretamente na API publica de proposito: quem chama
so precisa de fit/predict, e manter o modulo interno permite serializar o
wrapper inteiro no MLflow.
"""
import numpy as np
import torch
from torch import nn
from torch.utils.data import DataLoader, TensorDataset

from engineering.common.logging_utils import get_logger

logger = get_logger(__name__)


class _LstmNet(nn.Module):
    def __init__(self, n_features: int, hidden_size: int, num_layers: int, dropout: float):
        super().__init__()
        self.lstm = nn.LSTM(
            input_size=n_features,
            hidden_size=hidden_size,
            num_layers=num_layers,
            batch_first=True,
            dropout=dropout if num_layers > 1 else 0.0,
        )
        self.head = nn.Sequential(
            nn.Linear(hidden_size, hidden_size // 2),
            nn.ReLU(),
            nn.Dropout(dropout),
            nn.Linear(hidden_size // 2, 1),
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        out, _ = self.lstm(x)
        # Ultimo passo da sequencia: e o ciclo cujo RUL esta sendo previsto.
        return self.head(out[:, -1, :]).squeeze(-1)


class LstmRulRegressor:
    """LSTM com early stopping sobre um recorte de validacao interno.

    O recorte e feito POR UNIDADE quando os grupos sao informados. Separar por
    janela vazaria: janelas vizinhas do mesmo motor se sobrepoem em ate 29 dos
    30 passos, entao quase a mesma sequencia apareceria dos dois lados e o
    early stopping pararia tarde demais, no ponto de sobreajuste.
    """

    def __init__(
        self,
        hidden_size: int = 64,
        num_layers: int = 2,
        dropout: float = 0.2,
        learning_rate: float = 1e-3,
        batch_size: int = 256,
        max_epochs: int = 60,
        patience: int = 8,
        validation_fraction: float = 0.15,
        random_state: int = 42,
        device: str | None = None,
    ):
        self.hidden_size = hidden_size
        self.num_layers = num_layers
        self.dropout = dropout
        self.learning_rate = learning_rate
        self.batch_size = batch_size
        self.max_epochs = max_epochs
        self.patience = patience
        self.validation_fraction = validation_fraction
        self.random_state = random_state
        self.device = device or ("cuda" if torch.cuda.is_available() else "cpu")
        self.net_: _LstmNet | None = None

    def get_params(self, deep: bool = True) -> dict:
        """Compatibilidade com sklearn.base.clone, usado no laco de validacao."""
        return {
            "hidden_size": self.hidden_size,
            "num_layers": self.num_layers,
            "dropout": self.dropout,
            "learning_rate": self.learning_rate,
            "batch_size": self.batch_size,
            "max_epochs": self.max_epochs,
            "patience": self.patience,
            "validation_fraction": self.validation_fraction,
            "random_state": self.random_state,
            "device": self.device,
        }

    def set_params(self, **params):
        for k, v in params.items():
            setattr(self, k, v)
        return self

    def _split_validation(self, X: np.ndarray, y: np.ndarray, groups: np.ndarray | None):
        rng = np.random.default_rng(self.random_state)
        if groups is None:
            idx = rng.permutation(len(X))
            cut = int(len(X) * (1 - self.validation_fraction))
            return idx[:cut], idx[cut:]

        units = np.unique(groups)
        rng.shuffle(units)
        n_val = max(1, int(len(units) * self.validation_fraction))
        val_units = set(units[:n_val])
        mask = np.array([g in val_units for g in groups])
        return np.where(~mask)[0], np.where(mask)[0]

    def fit(self, X: np.ndarray, y: np.ndarray, groups: np.ndarray | None = None):
        torch.manual_seed(self.random_state)

        train_idx, val_idx = self._split_validation(X, y, groups)
        loader = DataLoader(
            TensorDataset(
                torch.from_numpy(X[train_idx]).float(), torch.from_numpy(y[train_idx]).float()
            ),
            batch_size=self.batch_size,
            shuffle=True,
        )
        X_val = torch.from_numpy(X[val_idx]).float().to(self.device)
        y_val = torch.from_numpy(y[val_idx]).float().to(self.device)

        self.net_ = _LstmNet(X.shape[2], self.hidden_size, self.num_layers, self.dropout).to(self.device)
        optimizer = torch.optim.Adam(self.net_.parameters(), lr=self.learning_rate)
        loss_fn = nn.MSELoss()

        best_loss, best_state, epochs_without_gain = float("inf"), None, 0
        for epoch in range(1, self.max_epochs + 1):
            self.net_.train()
            for xb, yb in loader:
                xb, yb = xb.to(self.device), yb.to(self.device)
                optimizer.zero_grad()
                loss_fn(self.net_(xb), yb).backward()
                optimizer.step()

            self.net_.eval()
            with torch.no_grad():
                val_loss = float(loss_fn(self.net_(X_val), y_val))

            if val_loss < best_loss - 1e-4:
                best_loss, epochs_without_gain = val_loss, 0
                best_state = {k: v.detach().clone() for k, v in self.net_.state_dict().items()}
            else:
                epochs_without_gain += 1
                if epochs_without_gain >= self.patience:
                    logger.info("    early stopping na epoca %d (val rmse=%.2f)", epoch, val_loss**0.5)
                    break

        if best_state is not None:
            self.net_.load_state_dict(best_state)
        return self

    def predict(self, X: np.ndarray) -> np.ndarray:
        if self.net_ is None:
            raise RuntimeError("Modelo nao treinado: chame fit() antes de predict().")
        self.net_.eval()
        outputs = []
        with torch.no_grad():
            for start in range(0, len(X), self.batch_size):
                batch = torch.from_numpy(X[start : start + self.batch_size]).float().to(self.device)
                outputs.append(self.net_(batch).cpu().numpy())
        return np.concatenate(outputs)
