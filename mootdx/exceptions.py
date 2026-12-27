class MootdxException(Exception):
    """Base notifier exception. Catch this to catch all of :mod:`notifiers` errors"""

    def __init__(self, *args, **kwargs):
        """
        Looks for ``provider``, ``message`` and ``data`` in kwargs
        :param args: Exception arguments
        :param kwargs: Exception kwargs
        """
        self.provider = kwargs.get('provider')
        self.response = kwargs.get('response')

        self.message = kwargs.get('message')
        self.data = kwargs.get('data')

        super().__init__(self.message)

    def __repr__(self):
        return f'<MOOTDXError: {self.message}>'


class MootdxValidationException(Exception):
    def __init__(self, *args, **kwargs):
        pass


class MootdxModuleNotFoundError(Exception):
    def __init__(self, *args, **kwargs):
        pass


class FileNeedRefresh(FileNotFoundError):
    pass


class PaginationError(RuntimeError):
    """A complete result could not be obtained within the pagination budget."""

    def __init__(self, operation, symbol, start, attempt, reason):
        self.operation = operation
        self.symbol = symbol
        self.start = start
        self.attempt = attempt
        self.reason = reason
        super().__init__(f'{operation}({symbol}) failed at start={start}, attempt={attempt}: {reason}')


class QuoteBatchError(RuntimeError):
    """Batch stopped at the first failure; errors contain input positions."""

    def __init__(self, errors, *, batch_positions=None):
        self.errors = errors
        self.batch_positions = batch_positions
        first = errors[0]
        where = f"position {first['position']}" if batch_positions is None else f'batch positions {batch_positions}'
        super().__init__(f"quotes_batch failed at {where}: {first['kind']}")
