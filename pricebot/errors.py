class AdapterError(RuntimeError):
    """Erro de integração de um adaptador."""


class StrategyNotSupported(AdapterError):
    """O site não oferece esta estratégia de coleta."""


class AccessRestricted(AdapterError):
    """A coleta parou por login, CAPTCHA ou bloqueio."""
