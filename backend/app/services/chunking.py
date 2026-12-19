def iter_chunks(content: str, chunk_size: int = 1500, overlap: int = 200):
    """Yield unchanged source slices with one-based line bounds in linear time."""
    if not 0 <= overlap < chunk_size:
        raise ValueError("Overlap must be smaller than the chunk size.")
    start, line = 0, 1
    while start < len(content):
        end = min(start + chunk_size, len(content))
        chunk = content[start:end]
        yield {"content": chunk, "start_line": line, "end_line": line + chunk.count("\n")}
        if end == len(content):
            break
        next_start = end - overlap
        line += content.count("\n", start, next_start)
        start = next_start


def chunk_file(content: str, chunk_size: int = 1500, overlap: int = 200) -> list[dict]:
    return list(iter_chunks(content, chunk_size, overlap))
