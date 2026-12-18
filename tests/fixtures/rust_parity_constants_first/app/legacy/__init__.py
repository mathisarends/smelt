def chunk_size(requested):
    return min(requested, _MAX_CHUNK_SIZE)


_MAX_CHUNK_SIZE = 250
