import os
import zipfile
import zlib
import logging

logger = logging.getLogger(__name__)

IGNORE_DIRS = {
    "node_modules", ".git", "dist", "build", "coverage", 
    "__pycache__", ".next", "__MACOSX", ".turbo", ".cache"
}

SUPPORTED_EXTENSIONS = {
    ".py": "Python",
    ".js": "JavaScript",
    ".mjs": "JavaScript",
    ".cjs": "JavaScript",
    ".ts": "TypeScript",
    ".tsx": "TypeScript",
    ".jsx": "JavaScript",
    ".java": "Java",
    ".dart": "Dart",
    ".json": "JSON",
    ".md": "Markdown",
    ".html": "HTML",
    ".css": "CSS",
    ".scss": "SCSS",
    ".sass": "Sass",
    ".less": "Less",
    ".yaml": "YAML",
    ".yml": "YAML",
    ".sh": "Shell",
    ".bash": "Shell",
    ".sql": "SQL",
    ".toml": "TOML",
    ".ini": "INI",
    ".svg": "SVG",
    ".xml": "XML",
    ".txt": "Text",
}

SPECIAL_FILENAMES = {
    "Dockerfile": "Dockerfile",
    "compose.yaml": "YAML",
    "compose.yml": "YAML",
    "docker-compose.yaml": "YAML",
    "docker-compose.yml": "YAML",
    "Makefile": "Makefile",
    "LICENSE": "Text",
    ".dockerignore": "Dockerignore",
    ".gitignore": "Gitignore",
    ".eslintignore": "Eslintignore",
    ".eslintrc.js": "JavaScript",
    ".eslintrc.json": "JSON",
    ".eslintrc.yaml": "YAML",
    ".eslintrc.yml": "YAML",
    ".eslintrc": "JSON",
    ".env.example": "Configuration",
    ".prettierrc": "JSON",
    ".prettierignore": "Text",
}

import re

# Secret and private credential detection patterns (Task 6)
SECRET_PATTERNS = [
    re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH )?PRIVATE KEY-----"),
    re.compile(r"AIza[0-9A-Za-z\-_]{35}"), # Google API Key
    re.compile(r"AKIA[0-9A-Z]{16}"),       # AWS Access Key
    re.compile(r"gh[pousr]_[A-Za-z0-9_]{36,255}"), # GitHub Token
    re.compile(r"(?:bearer|token|apikey|secret|password)\s*[:=]\s*['\"][A-Za-z0-9_\-\.]{20,}['\"]", re.IGNORECASE),
]

def contains_secret_material(content: str) -> bool:
    """Detects embedded credentials and secrets in source content before persistence or embedding."""
    if not content or len(content) < 8:
        return False
    for pat in SECRET_PATTERNS:
        if pat.search(content):
            return True
    return False

def is_sensitive_path(path: str) -> bool:
    """Identifies sensitive configuration, secret, and credential files to exclude from storage and indexing."""
    basename = os.path.basename(path).lower()
    # Exclude all .env variants except .env.example
    if basename.startswith(".env") and basename != ".env.example":
        return True
    _, ext = os.path.splitext(basename)
    if ext in {".pem", ".key", ".pfx", ".p12", ".tfstate", ".crt", ".cer"}:
        return True
    if basename in {"id_rsa", "id_dsa", "id_ecdsa", "id_ed25519", "credentials", "secrets.json"}:
        return True
    if basename.startswith("service-account") and basename.endswith(".json"):
        return True
    return False

BINARY_EXTENSIONS = {
    ".png", ".jpg", ".jpeg", ".gif", ".ico", ".webp",
    ".pdf", ".zip", ".tar", ".gz", ".bin", ".exe", ".wasm"
}

ALLOWED_DOTDIRS = {".github", ".vscode"}
ALLOWED_DOTFILES = set(SPECIAL_FILENAMES.keys())

MAX_FILE_SIZE_BYTES = 25 * 1024 * 1024  # 25MB max per file
MAX_TOTAL_UNCOMPRESSED_BYTES = 250 * 1024 * 1024  # 250MB total
MAX_TOTAL_FILES = 5000
MAX_NESTING_DEPTH = 10
MAX_DECOMPRESSION_RATIO = 100

def is_safe_zip_path(base_dir: str, member_name: str) -> bool:
    """
    Validates that member_name resolves strictly within base_dir.
    Rejects:
    - Path traversal with ../ or ..\\
    - Absolute paths (/foo, \\foo, C:\\foo)
    - Null bytes or control characters
    - Canonical path escapes outside base_dir
    """
    if not member_name or re.search(r"[\x00-\x1f\x7f]", member_name):
        return False
        
    normalized = member_name.replace('\\', '/')
    
    # Disallow absolute paths (Unix leading slash or Windows drive letters like C:)
    if normalized.startswith('/'):
        return False
    if len(normalized) >= 2 and normalized[1] == ':':
        return False
    # Disallow UNC paths (e.g. //server/share)
    if normalized.startswith('//'):
        return False
        
    segments = [s for s in normalized.split('/') if s]
    if any(s == '..' for s in segments):
        return False
        
    base_abs = os.path.abspath(base_dir)
    target_abs = os.path.abspath(os.path.join(base_abs, *segments))
    
    # Target must be strictly inside base_abs or equal to base_abs
    common = os.path.commonpath([base_abs, target_abs])
    return common == base_abs

def is_zip_symlink(member: zipfile.ZipInfo) -> bool:
    """Returns True if the ZipInfo entry represents a symbolic link."""
    # UNIX symlink mode check in external_attr (0o120000 = S_IFLNK)
    return ((member.external_attr >> 16) & 0o170000) == 0o120000

def detect_archive_wrapper_dir(namelist: list[str]) -> str | None:
    """
    Detect if an archive has a single top-level wrapper directory (standard in GitHub zipball downloads: {owner}-{repo}-{commit}/).
    Returns the wrapper directory name if every legitimate file/dir is nested inside it, otherwise None.
    """
    meaningful_names = [
        n.replace('\\', '/').strip('/')
        for n in namelist
        if n and not n.startswith('__MACOSX/') and not n.startswith('.')
    ]
    if not meaningful_names:
        return None
        
    first_parts = set()
    for name in meaningful_names:
        parts = [p for p in name.split('/') if p]
        if parts:
            first_parts.add(parts[0])
            
    # If all entries belong to the exact same single top-level directory
    if len(first_parts) == 1:
        wrapper = list(first_parts)[0]
        # Only treat as wrapper if there are actual files or subdirectories underneath it
        has_children = any(
            len(name.split('/')) > 1 for name in meaningful_names
        )
        if has_children:
            return wrapper
            
    return None

def normalize_file_path(rel_path: str, wrapper_dir: str | None = None) -> str:
    """
    Normalizes a relative file path:
    - Converts backslashes to forward slashes.
    - Strips the detected archive wrapper directory segment if present.
    - Strips leading and trailing slashes.
    """
    normalized = rel_path.replace('\\', '/')
    while normalized.startswith('./'):
        normalized = normalized[2:]
    normalized = normalized.strip('/')
    if wrapper_dir:
        wrapper_prefix = f"{wrapper_dir.strip('/')}/"
        if normalized.startswith(wrapper_prefix):
            normalized = normalized[len(wrapper_prefix):]
    return normalized

def is_ignored_path(path: str) -> bool:
    if is_sensitive_path(path):
        return True
    normalized = path.replace('\\', '/')
    parts = normalized.split('/')
    for part in parts:
        if part in IGNORE_DIRS:
            return True
        if part in {".DS_Store", "Thumbs.db"}:
            return True
        if part.startswith('.'):
            if part not in ALLOWED_DOTFILES and part not in ALLOWED_DOTDIRS:
                return True
    return False

def detect_language(filename: str) -> str | None:
    if filename in SPECIAL_FILENAMES:
        return SPECIAL_FILENAMES[filename]
    if filename.endswith(".d.ts"):
        return "TypeScript"
    _, ext = os.path.splitext(filename)
    ext_lower = ext.lower()
    if ext_lower in SUPPORTED_EXTENSIONS:
        return SUPPORTED_EXTENSIONS[ext_lower]
    if ext_lower in BINARY_EXTENSIONS:
        return "Binary"
    return None

class ArchiveError(ValueError):
    """A fixed, client-safe archive diagnostic. Never interpolate member names."""
    status_code = 400


class ArchiveLimit(ArchiveError):
    status_code = 413


def source_text(data: bytes | str) -> tuple[str | None, str | None]:
    """Preserve exact UTF-8 code points, BOM, escapes and line endings for Git and citations."""
    if isinstance(data, bytes):
        if data.startswith((b"\xff\xfe", b"\xfe\xff", b"\x00\x00\xfe\xff")):
            return None, "Unsupported encoding. Save the file as UTF-8."
        try:
            data = data.decode("utf-8", errors="strict")
        except UnicodeDecodeError:
            return None, "Invalid UTF-8. Check the file encoding."
    if "\x00" in data:
        return None, "Contains a NUL byte. Source omitted to preserve the original code."
    if re.search(r"[\ud800-\udfff]", data):
        return None, "Invalid Unicode text."
    if re.search(r"[\x01-\x08\x0e-\x1f\x7f]", data):
        return None, "Binary content or unsupported control characters."
    return data, None


def iter_archive_files(zip_filepath: str):
    """Read at most one member at a time. No archive paths are written to disk."""
    from app.core.config import settings

    if os.path.getsize(zip_filepath) > settings.MAX_UPLOAD_SIZE_MB * 1024**2:
        raise ArchiveLimit(f"Archive exceeds the {settings.MAX_UPLOAD_SIZE_MB} MB upload limit.")
    try:
        with zipfile.ZipFile(zip_filepath) as archive:
            members = [m for m in archive.infolist() if not m.is_dir()]
            if len(members) > MAX_TOTAL_FILES:
                raise ArchiveLimit(f"Archive contains {len(members)} files. Maximum is {MAX_TOTAL_FILES}.")
            if sum(m.file_size for m in members) > MAX_TOTAL_UNCOMPRESSED_BYTES:
                raise ArchiveLimit(f"Archive exceeds the {MAX_TOTAL_UNCOMPRESSED_BYTES // 1024**2} MB expanded size limit.")
            wrapper = detect_archive_wrapper_dir(archive.namelist())
            seen = set()
            for member in members:
                # ZipInfo.filename silently truncates names at NUL.
                if is_zip_symlink(member) or not is_safe_zip_path("/", member.orig_filename):
                    continue
                if (member.file_size > 1024**2 and
                        member.file_size > MAX_DECOMPRESSION_RATIO * member.compress_size):
                    raise ArchiveLimit("Decompression bomb detected. Reduce the archive compression ratio.")
                parts = [s for s in member.filename.replace("\\", "/").split("/") if s and s != "."]
                if not parts:
                    continue
                path = normalize_file_path("/".join(parts), wrapper)
                language = detect_language(parts[-1])
                if not language or is_ignored_path(path):
                    continue
                if path in seen:
                    raise ArchiveError("Duplicate file paths in archive. Remove duplicates and retry.")
                seen.add(path)
                content = reason = None
                if member.file_size > MAX_FILE_SIZE_BYTES:
                    reason = f"File exceeds the {MAX_FILE_SIZE_BYTES // 1024**2} MB file limit."
                elif len(parts) > MAX_NESTING_DEPTH:
                    reason = f"File exceeds the nesting limit of {MAX_NESTING_DEPTH} levels."
                elif language == "Binary":
                    reason = "Binary asset. Only file metadata is available."
                elif member.flag_bits & 1:
                    reason = "Encrypted archive member."
                elif member.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                    reason = "Unsupported compression. Use a stored or deflated ZIP."
                else:
                    with archive.open(member) as stream:
                        content, reason = source_text(stream.read(MAX_FILE_SIZE_BYTES + 1))
                    if content and contains_secret_material(content):
                        continue
                yield dict(path=path, language=language, size=member.file_size, content=content,
                           is_binary=language == "Binary", skip_reason=reason)
    except (zipfile.BadZipFile, zipfile.LargeZipFile, UnicodeError, EOFError, zlib.error) as exc:
        raise ArchiveError("Invalid or corrupted ZIP archive. Create a new ZIP and retry.") from exc


def extract_and_scan_zip(zip_filepath: str) -> list[dict]:
    """Compatibility for callers that need the complete scan."""
    return list(iter_archive_files(zip_filepath))
