import logging

__all__ = ["chunk_size"]

logger = logging.getLogger(__name__)


def chunk_size(requested):
    return min(requested, _MAX_CHUNK_SIZE)


# The service rejects larger chunks.
_MAX_CHUNK_SIZE = 250
_DEFAULT = chunk_size
