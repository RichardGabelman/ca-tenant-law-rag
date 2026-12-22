"""Loads and filters California law sections from the pubinfo dataset."""

import os

import pandas as pd
from dotenv import load_dotenv

load_dotenv()

PUBINFO_DIR = os.getenv("PUBINFO_DIR", "../../pubinfo_2025")
CA_LEGINFO_BASE_URL = (
    "https://leginfo.legislature.ca.gov/faces/codes_displaySection.xhtml"
)
DEFAULT_CODE = "CIV"
DEFAULT_MIN_SECTION = 1940.0
DEFAULT_MAX_SECTION = 1954.0


def citation_url(section_num: str, code: str = DEFAULT_CODE) -> str:
    return f"{CA_LEGINFO_BASE_URL}?lawCode={code}&sectionNum={section_num}"


def parse_lob(lob_path: str) -> dict:
    """Parse a California Legislative LOB file into structured text."""
    from bs4 import BeautifulSoup, FeatureNotFound

    with open(lob_path, "rb") as f:
        content = f.read().decode("utf-8", errors="replace")

    try:
        soup = BeautifulSoup(content, "xml")
    except FeatureNotFound:
        # lxml is preferred for XML; fall back to the stdlib-backed parser if absent.
        soup = BeautifulSoup(content, "html.parser")
    subdivisions = []
    full_text_parts = []

    for p in soup.find_all("p"):
        for span in p.find_all("span"):
            span.decompose()
        text = " ".join(p.get_text(strip=True).split())
        if text:
            subdivisions.append(text)
            full_text_parts.append(text)

    return {"full_text": "\n".join(full_text_parts), "subdivisions": subdivisions}


def load_tenant_sections(
    pubinfo_dir: str = PUBINFO_DIR,
    *,
    code: str = DEFAULT_CODE,
    min_section: float = DEFAULT_MIN_SECTION,
    max_section: float = DEFAULT_MAX_SECTION,
) -> pd.DataFrame:
    """Filters LAW_SECTION_TBL to the configured code/section range."""
    df = pd.read_csv(
        os.path.join(pubinfo_dir, "LAW_SECTION_TBL.dat"),
        sep="\t",
        encoding="latin-1",
        header=0,
    )
    df.columns = [
        "section_id",
        "code",
        "section_num",
        "statute_year",
        "chapter",
        "col5",
        "col6",
        "uuid",
        "col8",
        "col9",
        "col10",
        "col11",
        "col12",
        "enactment_history",
        "lob_file",
        "active_flag",
        "source",
        "updated_at",
    ]

    code_token = f"`{code}`"
    filtered = df[df["code"] == code_token].copy()
    filtered["section_num_clean"] = (
        filtered["section_num"].str.strip("`").str.rstrip(".")
    )
    filtered["section_num_float"] = pd.to_numeric(
        filtered["section_num_clean"], errors="coerce"
    )

    selected = filtered[
        filtered["section_num_float"].between(min_section, max_section)
    ].copy()
    selected = selected.sort_values("section_num_float")
    return selected


def build_chunks(
    pubinfo_dir: str = PUBINFO_DIR,
    *,
    code: str = DEFAULT_CODE,
    min_section: float = DEFAULT_MIN_SECTION,
    max_section: float = DEFAULT_MAX_SECTION,
) -> list[dict]:
    """Parse all selected sections into embeddable chunks."""
    sections = load_tenant_sections(
        pubinfo_dir,
        code=code,
        min_section=min_section,
        max_section=max_section,
    )
    chunks = []
    errors = []

    for _, row in sections.iterrows():
        section_num = row["section_num_clean"]
        lob_path = os.path.join(pubinfo_dir, row["lob_file"])

        try:
            parsed = parse_lob(lob_path)
            chunk = {
                "section_num": section_num,
                "section_id": row["section_id"].strip("`"),
                "enactment_history": row["enactment_history"].strip("`")
                if pd.notna(row["enactment_history"])
                else "",
                "full_text": parsed["full_text"],
                "subdivisions": parsed["subdivisions"],
                "citation_url": citation_url(section_num, code=code),
                "code": code,
            }
            chunks.append(chunk)
        except (FileNotFoundError, ValueError) as e:
            errors.append(f"{section_num} - {e}")
            print(f"{section_num} - {e}")

    if errors:
        print(f"Failed to parse {len(errors)}/{len(sections)} sections")
    if not chunks and len(sections):
        raise RuntimeError(
            f"Failed to parse any of the {len(sections)} sections; first errors: {errors[:3]}"
        )

    return chunks
