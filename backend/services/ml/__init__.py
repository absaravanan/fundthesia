"""Finance ML helpers ported from ather (price panels, leak-free features, walk-forward splits).

Ported: ``data`` and ``features`` (numpy + pandas). Not ported: ``models``, ``backtest``, ``experiment``,
``tasks``, ``notify``, ``mcp_seed``; they need scikit-learn, scipy, lightgbm, skops and mlflow, which are
not in this repo's lock.
"""
