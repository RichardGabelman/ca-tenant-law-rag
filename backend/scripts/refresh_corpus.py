#!/usr/bin/env python3
"""Download CA LegInfo pubinfo, build a tenant-law Chroma corpus, and optionally deploy it.

Examples:
  python backend/scripts/refresh_corpus.py --local-only
  python backend/scripts/refresh_corpus.py --download-only
  python backend/scripts/refresh_corpus.py --build-only --pubinfo-dir data/pubinfo_2027
  python backend/scripts/refresh_corpus.py --deploy --vps-host my-vps
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_DIR = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

# Load backend/.env explicitly so GROQ_API_KEY / ENRICH_MODEL are available
# regardless of the caller's working directory.
try:
    from dotenv import load_dotenv
except ImportError:
    pass
else:
    load_dotenv(BACKEND_DIR / ".env")

# Keep defaults aligned with ingest modules, but avoid importing heavy deps at import time.
DEFAULT_CODE = "CIV"
DEFAULT_MIN_SECTION = 1940.0
DEFAULT_MAX_SECTION = 1954.0
EMBED_MODEL_NAME = "all-MiniLM-L6-v2"
ENRICH_MODEL_NAME = "meta-llama/llama-4-scout-17b-16e-instruct"

DOWNLOAD_BASE = "https://downloads.leginfo.legislature.ca.gov"
DEFAULT_DATA_DIR = REPO_DIR / "data"
# LegInfo is behind Cloudflare and rejects Python's default urllib User-Agent (403).
USER_AGENT = "Mozilla/5.0 (compatible; ca-tenant-law-rag-corpus-refresh/1.0)"


class _LinkParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.hrefs: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() != "a":
            return
        for k, v in attrs:
            if k.lower() == "href" and v:
                self.hrefs.append(v)


@dataclass
class SourceZip:
    name: str
    url: str
    year: int


def log(msg: str) -> None:
    print(msg, flush=True)


def http_request(url: str, *, method: str = "GET", headers: dict[str, str] | None = None):
    req_headers = {"User-Agent": USER_AGENT}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, method=method, headers=req_headers)
    return urllib.request.urlopen(req, timeout=60)


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source-url", help="Explicit pubinfo_YYYY.zip URL to download")
    p.add_argument("--year", type=int, help="Specific pubinfo year to use (e.g. 2027)")
    p.add_argument(
        "--data-dir", default=str(DEFAULT_DATA_DIR), help="Local data/cache directory"
    )
    p.add_argument(
        "--pubinfo-dir", help="Existing extracted pubinfo directory to use/build from"
    )
    p.add_argument(
        "--cache-dir",
        help="Cache dir for per-section enrichment JSON (default: <data-dir>/enrichment_cache)",
    )
    p.add_argument(
        "--chroma-out",
        help="Output Chroma directory (default: <data-dir>/chroma_db.next)",
    )
    p.add_argument("--collection", default="tenant_rights")
    p.add_argument("--code", default=DEFAULT_CODE)
    p.add_argument("--min-section", type=float, default=DEFAULT_MIN_SECTION)
    p.add_argument("--max-section", type=float, default=DEFAULT_MAX_SECTION)
    p.add_argument("--embed-model", default=EMBED_MODEL_NAME)
    p.add_argument(
        "--enrich-model", default=os.getenv("ENRICH_MODEL", ENRICH_MODEL_NAME)
    )
    p.add_argument("--download-only", action="store_true")
    p.add_argument("--extract-only", action="store_true")
    p.add_argument(
        "--build-only",
        action="store_true",
        help="Skip download/extract; requires --pubinfo-dir",
    )
    p.add_argument("--skip-build", action="store_true")
    p.add_argument(
        "--local-only",
        action="store_true",
        help="Do not deploy (default behavior unless --deploy)",
    )
    p.add_argument(
        "--deploy",
        action="store_true",
        help="Rsync built DB to VPS and restart service",
    )
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--force-download", action="store_true")
    p.add_argument(
        "--keep-existing-chroma",
        action="store_true",
        help="Do not delete --chroma-out before build",
    )

    # Deploy settings (defaults match existing workflow/layout)
    p.add_argument("--vps-host", default=os.getenv("VPS_HOST", ""))
    p.add_argument("--vps-user", default=os.getenv("VPS_USER", ""))
    p.add_argument("--vps-port", default=os.getenv("VPS_PORT", "22"))
    p.add_argument(
        "--vps-app-dir", default=os.getenv("VPS_APP_DIR", "~/ca-tenant-law-rag/backend")
    )
    p.add_argument(
        "--vps-chroma-dir",
        default=os.getenv("VPS_CHROMA_DIR", "~/ca-tenant-law-rag/backend/chroma_db"),
    )
    p.add_argument("--pm2-name", default=os.getenv("PM2_NAME", "tenant-backend"))
    p.add_argument("--ssh-key", default=os.getenv("VPS_SSH_KEY", ""))
    return p.parse_args()


def http_head(url: str) -> dict[str, str]:
    with http_request(url, method="HEAD") as resp:
        return {k.lower(): v for k, v in resp.headers.items()}


def discover_source_zip(
    *, year: int | None = None, source_url: str | None = None
) -> SourceZip:
    if source_url:
        name = source_url.rstrip("/").split("/")[-1]
        m = name.replace("pubinfo_", "").replace(".zip", "")
        if not m.isdigit():
            raise RuntimeError(f"Could not infer year from source URL: {source_url}")
        return SourceZip(name=name, url=source_url, year=int(m))
    if year:
        name = f"pubinfo_{year}.zip"
        return SourceZip(name=name, url=f"{DOWNLOAD_BASE}/{name}", year=year)

    with http_request(DOWNLOAD_BASE + "/") as resp:
        html = resp.read().decode("utf-8", errors="replace")
    parser = _LinkParser()
    parser.feed(html)
    years: list[int] = []
    for href in parser.hrefs:
        name = href.rsplit("/", 1)[-1]
        if name.startswith("pubinfo_") and name.endswith(".zip"):
            middle = name[len("pubinfo_") : -len(".zip")]
            if middle.isdigit() and len(middle) == 4:
                years.append(int(middle))
    if not years:
        raise RuntimeError(f"No pubinfo_YYYY.zip links found at {DOWNLOAD_BASE}/")

    # Session zips (pubinfo_YYYY.zip) contain LAW_SECTION_TBL.dat; daily zips do not.
    # Prefer the newest session zip that actually includes the law-section table.
    fallback = SourceZip(
        name=f"pubinfo_{max(years)}.zip",
        url=f"{DOWNLOAD_BASE}/pubinfo_{max(years)}.zip",
        year=max(years),
    )
    for y in sorted(set(years), reverse=True):
        candidate = SourceZip(
            name=f"pubinfo_{y}.zip", url=f"{DOWNLOAD_BASE}/pubinfo_{y}.zip", year=y
        )
        try:
            if zip_has_member(candidate.url, "LAW_SECTION_TBL.dat"):
                log(f"Selected source: {candidate.name} (contains LAW_SECTION_TBL.dat)")
                return candidate
            log(f"Skipping {candidate.name}: no LAW_SECTION_TBL.dat")
        except Exception as e:
            log(f"Could not inspect {candidate.name} ({e}); trying next")
    log(f"Using fallback source: {fallback.name}")
    return fallback


def zip_has_member(url: str, member: str) -> bool:
    """Read a remote zip's central directory with HTTP Range requests (a few KB)."""
    import io

    head = http_head(url)
    size = int(head.get("content-length", "0"))
    if not size or head.get("accept-ranges") == "none":
        raise RuntimeError("server does not advertise range-capable zip")

    class RangeFile(io.RawIOBase):
        def __init__(self) -> None:
            self.pos = 0

        def seekable(self) -> bool:
            return True

        def readable(self) -> bool:
            return True

        def tell(self) -> int:
            return self.pos

        def seek(self, offset: int, whence: int = os.SEEK_SET) -> int:
            if whence == os.SEEK_SET:
                self.pos = offset
            elif whence == os.SEEK_CUR:
                self.pos += offset
            elif whence == os.SEEK_END:
                self.pos = size + offset
            else:
                raise ValueError(f"invalid whence: {whence}")
            return self.pos

        def read(self, n: int = -1) -> bytes:
            if n is None or n < 0:
                n = size - self.pos
            if self.pos >= size or n <= 0:
                return b""
            end = min(size - 1, self.pos + n - 1)
            with http_request(
                url, headers={"Range": f"bytes={self.pos}-{end}"}
            ) as resp:
                data = resp.read()
            self.pos += len(data)
            return data

        def readinto(self, b) -> int:
            data = self.read(len(b))
            b[: len(data)] = data
            return len(data)

    with zipfile.ZipFile(io.BufferedReader(RangeFile()), "r") as zf:
        try:
            zf.getinfo(member)
            return True
        except KeyError:
            return False


def download_file(
    url: str, dest: Path, *, force: bool = False, dry_run: bool = False
) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    meta_path = dest.with_suffix(dest.suffix + ".meta.json")
    head = http_head(url)
    remote_size = int(head.get("content-length", "0") or 0)
    remote_modified = head.get("last-modified", "")

    if dest.exists() and not force:
        local_size = dest.stat().st_size
        try:
            local_meta = (
                json.loads(meta_path.read_text(encoding="utf-8"))
                if meta_path.exists()
                else {}
            )
        except json.JSONDecodeError:
            local_meta = {}
        size_match = bool(remote_size) and local_size == remote_size
        modified_match = bool(remote_modified) and local_meta.get("last_modified") == remote_modified
        if size_match and (not remote_modified or modified_match):
            log(f"Download up-to-date (size/modified match): {dest}")
            return dest
        log(
            f"Re-downloading {dest.name} "
            f"(local={local_size} remote={remote_size}, "
            f"local_modified={local_meta.get('last_modified')} remote_modified={remote_modified})"
        )
    if dry_run:
        log(f"[dry-run] would download {url} -> {dest}")
        return dest

    tmp = dest.with_suffix(dest.suffix + ".part")
    with http_request(url) as resp, open(tmp, "wb") as f:
        total = int(resp.headers.get("Content-Length", "0") or 0)
        downloaded = 0
        last_pct = -1
        while True:
            chunk = resp.read(1024 * 1024)
            if not chunk:
                break
            f.write(chunk)
            downloaded += len(chunk)
            if total:
                pct = int(downloaded * 100 / total)
                if pct >= last_pct + 5:
                    log(
                        f"  downloading {dest.name}: {pct}% ({downloaded}/{total} bytes)"
                    )
                    last_pct = pct
    os.replace(tmp, dest)
    if remote_modified:
        meta_path.write_text(
            json.dumps({"last_modified": remote_modified, "size": dest.stat().st_size}, indent=2),
            encoding="utf-8",
        )
    log(f"Downloaded: {dest} ({dest.stat().st_size} bytes)")
    return dest


def selected_lob_names(
    pubinfo_dir: Path, *, code: str, min_section: float, max_section: float
) -> list[str]:
    from ingest.load import load_tenant_sections

    df = load_tenant_sections(
        str(pubinfo_dir), code=code, min_section=min_section, max_section=max_section
    )
    lobs = [str(x) for x in df["lob_file"].tolist() if isinstance(x, str) and x]
    if not lobs:
        raise RuntimeError(
            f"No sections selected for code={code} min={min_section} max={max_section} in {pubinfo_dir}"
        )
    return lobs


def extract_needed(
    zip_path: Path,
    out_dir: Path,
    *,
    code: str,
    min_section: float,
    max_section: float,
    dry_run: bool = False,
) -> Path:
    if dry_run:
        log(
            f"[dry-run] would extract LAW_SECTION_TBL.dat + selected lobs from {zip_path} to {out_dir}"
        )
        return out_dir

    out_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path, "r") as zf:
        names = set(zf.namelist())
        if "LAW_SECTION_TBL.dat" not in names:
            raise RuntimeError(f"LAW_SECTION_TBL.dat not found in {zip_path}")
        # Extract LAW_SECTION_TBL.dat first so we can compute the selected LOBs.
        target = out_dir / "LAW_SECTION_TBL.dat"
        if (
            not target.exists()
            or target.stat().st_size != zf.getinfo("LAW_SECTION_TBL.dat").file_size
        ):
            log("Extracting LAW_SECTION_TBL.dat")
            zf.extract("LAW_SECTION_TBL.dat", out_dir)
        else:
            log("LAW_SECTION_TBL.dat already extracted")

        lobs = selected_lob_names(
            out_dir, code=code, min_section=min_section, max_section=max_section
        )
        missing = [lob for lob in lobs if lob not in names]
        if missing:
            raise RuntimeError(
                f"Selected LOBs missing from zip: {missing[:5]}{'...' if len(missing) > 5 else ''}"
            )

        extracted = 0
        skipped = 0
        for lob in lobs:
            dest = out_dir / lob
            info = zf.getinfo(lob)
            if dest.exists() and dest.stat().st_size == info.file_size:
                skipped += 1
                continue
            zf.extract(lob, out_dir)
            extracted += 1
        log(
            f"LOBs: {len(lobs)} selected, {extracted} extracted, {skipped} already present"
        )
    return out_dir


def sha256_file(path: Path) -> str:
    import hashlib

    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def build_manifest(
    *,
    source: SourceZip | None,
    zip_path: Path | None,
    pubinfo_dir: Path,
    code: str,
    min_section: float,
    max_section: float,
    build_result: dict,
) -> dict:
    from ingest.load import load_tenant_sections

    sections = load_tenant_sections(
        str(pubinfo_dir), code=code, min_section=min_section, max_section=max_section
    )
    manifest = {
        "built_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "source": {
            "name": source.name if source else None,
            "url": source.url if source else None,
            "year": source.year if source else None,
            "zip_path": str(zip_path) if zip_path else None,
            "zip_sha256": sha256_file(zip_path)
            if zip_path and zip_path.exists()
            else None,
        },
        "pubinfo_dir": str(pubinfo_dir),
        "scope": {"code": code, "min_section": min_section, "max_section": max_section},
        "sections_selected": len(sections),
        "section_numbers": sections["section_num_clean"].tolist(),
        "build": build_result,
        "models": {
            "embedding": build_result.get("model_name"),
            "enrichment": os.getenv("ENRICH_MODEL", ENRICH_MODEL_NAME),
        },
    }
    return manifest


def smoke_test(chroma_dir: Path, collection_name: str) -> dict:
    # Use the same query path as the app (Chroma persistent client) but avoid importing app globals.
    import chromadb
    from sentence_transformers import SentenceTransformer

    client = chromadb.PersistentClient(path=str(chroma_dir))
    collection = client.get_collection(collection_name)
    count = collection.count()
    model = SentenceTransformer(EMBED_MODEL_NAME)
    embedding = model.encode("My landlord hasn't returned my security deposit").tolist()
    res = collection.query(
        query_embeddings=[embedding], n_results=5, include=["metadatas", "distances"]
    )
    metas = (res.get("metadatas") or [[]])[0]
    sections = []
    for m in metas:
        sec = str(m.get("section_num"))
        if sec not in sections:
            sections.append(sec)
    return {"count": count, "top_sections": sections}


def run(
    cmd: list[str], *, dry_run: bool = False, check: bool = True
) -> subprocess.CompletedProcess:
    printable = " ".join(subprocess.list2cmdline([c]) for c in cmd)
    log(f"$ {printable}")
    if dry_run:
        return subprocess.CompletedProcess(cmd, 0)
    return subprocess.run(cmd, check=check)


def deploy(
    *,
    chroma_dir: Path,
    manifest_path: Path,
    host: str,
    user: str,
    port: str,
    app_dir: str,
    remote_chroma_dir: str,
    pm2_name: str,
    ssh_key: str,
    dry_run: bool,
) -> None:
    if not host:
        raise RuntimeError("--deploy requires --vps-host (or VPS_HOST env)")
    target = f"{user}@{host}" if user else host
    ssh_base = ["ssh", "-p", str(port)]
    if ssh_key:
        ssh_base += ["-i", ssh_key]
    ssh_base += [target]

    remote_next = remote_chroma_dir.rstrip("/") + ".next"
    remote_old = remote_chroma_dir.rstrip("/") + ".prev"

    run(
        [
            "rsync",
            "-az",
            "--delete",
            "-e",
            f"ssh -p {port}" + (f" -i {ssh_key}" if ssh_key else ""),
            f"{chroma_dir}/",
            f"{target}:{remote_next}/",
        ],
        dry_run=dry_run,
    )
    run(
        [
            "rsync",
            "-az",
            "-e",
            f"ssh -p {port}" + (f" -i {ssh_key}" if ssh_key else ""),
            str(manifest_path),
            f"{target}:{remote_next}/manifest.json",
        ],
        dry_run=dry_run,
    )

    remote_script = f"""
set -euo pipefail
APP_DIR={subprocess.list2cmdline([app_dir])}
CHROMA_DIR={subprocess.list2cmdline([remote_chroma_dir])}
NEXT_DIR={subprocess.list2cmdline([remote_next])}
OLD_DIR={subprocess.list2cmdline([remote_old])}
PM2_NAME={subprocess.list2cmdline([pm2_name])}
# Expand ~
APP_DIR=$(eval echo "$APP_DIR")
CHROMA_DIR=$(eval echo "$CHROMA_DIR")
NEXT_DIR=$(eval echo "$NEXT_DIR")
OLD_DIR=$(eval echo "$OLD_DIR")
test -d "$NEXT_DIR"
rm -rf "$OLD_DIR"
if [ -e "$CHROMA_DIR" ]; then mv "$CHROMA_DIR" "$OLD_DIR"; fi
mv "$NEXT_DIR" "$CHROMA_DIR"
if command -v pm2 >/dev/null 2>&1; then
  pm2 restart "$PM2_NAME"
else
  echo "pm2 not found on PATH; restart the service manually" >&2
  exit 1
fi
"""
    run(ssh_base + ["bash", "-lc", remote_script], dry_run=dry_run)
    log("Deploy complete.")


def main() -> int:
    args = parse_args()
    data_dir = Path(args.data_dir).resolve()
    downloads_dir = data_dir / "downloads"
    cache_dir = (
        Path(args.cache_dir).resolve()
        if args.cache_dir
        else (data_dir / "enrichment_cache")
    )
    chroma_out = (
        Path(args.chroma_out).resolve()
        if args.chroma_out
        else (data_dir / "chroma_db.next")
    )

    source: SourceZip | None = None
    zip_path: Path | None = None
    pubinfo_dir = Path(args.pubinfo_dir).resolve() if args.pubinfo_dir else None

    if args.build_only and not pubinfo_dir:
        print("--build-only requires --pubinfo-dir", file=sys.stderr)
        return 2

    if not args.build_only:
        source = discover_source_zip(year=args.year, source_url=args.source_url)
        zip_path = downloads_dir / source.name
        if (
            not args.skip_build
            or args.download_only
            or args.extract_only
            or not pubinfo_dir
        ):
            # Only download when we need to extract/build and don't already have an explicit pubinfo dir.
            if not pubinfo_dir or args.download_only or args.extract_only:
                download_file(
                    source.url,
                    zip_path,
                    force=args.force_download,
                    dry_run=args.dry_run,
                )

        if pubinfo_dir is None:
            pubinfo_dir = (data_dir / f"pubinfo_{source.year}").resolve()
        if not args.download_only:
            if not zip_path.exists() and not args.dry_run:
                # If using an explicit pubinfo dir, zip may not exist; that's fine.
                if not pubinfo_dir.exists():
                    raise RuntimeError(
                        f"No zip at {zip_path} and pubinfo dir missing: {pubinfo_dir}"
                    )
            if zip_path.exists():
                extract_needed(
                    zip_path,
                    pubinfo_dir,
                    code=args.code,
                    min_section=args.min_section,
                    max_section=args.max_section,
                    dry_run=args.dry_run,
                )
            else:
                log(f"Using existing pubinfo dir (no zip): {pubinfo_dir}")

    assert pubinfo_dir is not None
    if args.download_only or args.extract_only:
        log("Done (download/extract only).")
        return 0

    if args.skip_build:
        log("Skipping build.")
        return 0

    if chroma_out.exists() and not args.keep_existing_chroma and not args.dry_run:
        log(f"Removing existing output dir: {chroma_out}")
        shutil.rmtree(chroma_out)

    # Build
    if args.dry_run:
        log(f"[dry-run] would build chroma DB at {chroma_out} from {pubinfo_dir}")
        build_result = {
            "chroma_dir": str(chroma_out),
            "collection_name": args.collection,
            "sections_selected": None,
            "sections_embedded": None,
            "documents": None,
            "model_name": args.embed_model,
            "dry_run": True,
        }
    else:
        # Set enrichment model env for the summarizer module.
        os.environ["ENRICH_MODEL"] = args.enrich_model
        from ingest.embed import build_chroma_db

        build_result = build_chroma_db(
            pubinfo_dir=str(pubinfo_dir),
            chroma_dir=str(chroma_out),
            collection_name=args.collection,
            code=args.code,
            min_section=args.min_section,
            max_section=args.max_section,
            model_name=args.embed_model,
            cache_dir=str(cache_dir),
            reset=True,
        )

    manifest_path = chroma_out / "manifest.json"
    if args.dry_run:
        manifest = {
            "built_at": dt.datetime.now(dt.timezone.utc).isoformat(),
            "source": {
                "name": source.name if source else None,
                "url": source.url if source else None,
                "year": source.year if source else None,
                "zip_path": str(zip_path) if zip_path else None,
            },
            "pubinfo_dir": str(pubinfo_dir),
            "scope": {
                "code": args.code,
                "min_section": args.min_section,
                "max_section": args.max_section,
            },
            "build": build_result,
            "dry_run": True,
        }
        log(f"[dry-run] would write manifest to {manifest_path}")
    else:
        log(f"Build result: {build_result}")
        manifest = build_manifest(
            source=source,
            zip_path=zip_path,
            pubinfo_dir=pubinfo_dir,
            code=args.code,
            min_section=args.min_section,
            max_section=args.max_section,
            build_result=build_result,
        )
        chroma_out.mkdir(parents=True, exist_ok=True)
        manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        log(f"Wrote manifest: {manifest_path}")

        expected = manifest["sections_selected"]
        if expected and build_result.get("sections_embedded") != expected:
            raise RuntimeError(
                f"Build incomplete: embedded {build_result.get('sections_embedded')} of {expected} sections "
                f"(check GROQ_API_KEY / enrichment errors above)"
            )

        # Smoke test
        smoke = smoke_test(chroma_out, args.collection)
        log(f"Smoke test: {smoke}")
        manifest["smoke_test"] = smoke
        manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

        if smoke["count"] <= 0 or not smoke["top_sections"]:
            raise RuntimeError(
                f"Smoke test failed: empty collection or no query results (build result: {build_result})"
            )

    if args.deploy and not args.local_only:
        deploy(
            chroma_dir=chroma_out,
            manifest_path=manifest_path,
            host=args.vps_host,
            user=args.vps_user,
            port=str(args.vps_port),
            app_dir=args.vps_app_dir,
            remote_chroma_dir=args.vps_chroma_dir,
            pm2_name=args.pm2_name,
            ssh_key=args.ssh_key,
            dry_run=args.dry_run,
        )
    else:
        log("Local build complete (no deploy).")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
