class AnalysisError(Exception):
    pass


class InvalidOptionError(AnalysisError):
    def __init__(self, message: str, *, option: str, value: str) -> None:
        super().__init__(message)
        self.option = option
        self.value = value
