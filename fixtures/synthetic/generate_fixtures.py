from __future__ import annotations

import argparse
import csv
import io
import json
import random
from pathlib import Path
from typing import Any

from docx import Document
from openpyxl import Workbook
from PIL import Image, ImageDraw, ImageFont
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parent
FIXED_SEED = 20261214

ENGLISH_CSV_HEADERS = [
    "Facility",
    "Patient Name",
    "Phone",
    "Lab No",
    "Specimen",
    "Organism",
    "Antibiotic",
    "Result",
    "Specimen Date",
    "Age Group",
    "Sex",
    "Patient Setting",
]

SWAHILI_XLSX_HEADERS = [
    "Kituo",
    "Jina la Mgonjwa",
    "Simu",
    "Namba ya Maabara",
    "Sampuli",
    "Bakteria",
    "Dawa",
    "Matokeo",
    "Tarehe",
    "Kundi la Umri",
    "Jinsia",
    "Hali ya Mgonjwa",
]

FONT_CANDIDATES = (
    "DejaVuSans.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "LiberationSans-Regular.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "arial.ttf",
)

EN_CSV_ROWS: list[dict[str, Any]] = [
    {
        "facility": "Mbeya Zonal Referral Hospital",
        "patient_name": "Test Patient Alpha",
        "phone": "+255700000101",
        "lab_number_synthetic": "SYN-MZRH-2026-001",
        "specimen": "Urine",
        "organism": "Escherichia coli",
        "antibiotic": "Ciprofloxacin",
        "result": "R",
        "specimen_date": "2026-12-08",
        "age_group": "15-49",
        "sex": "F",
        "patient_setting": "outpatient",
        "expected_flags": [],
    },
    {
        "facility": "Mbeya Zonal Referral Hospital",
        "patient_name": "Test Patient Beta",
        "phone": "0700000102",
        "lab_number_synthetic": "SYN-MZRH-2026-002",
        "specimen": "Blood",
        "organism": "Klebsiella pneumoniae",
        "antibiotic": "Ceftriaxone",
        "result": "R",
        "specimen_date": "2026-12-09",
        "age_group": "50+",
        "sex": "M",
        "patient_setting": "inpatient",
        "expected_flags": [],
    },
    {
        "facility": "Mbeya Regional Referral Hospital",
        "patient_name": "Test Patient Gamma",
        "phone": "+255600000103",
        "lab_number_synthetic": "SYN-MRRH-2026-003",
        "specimen": "Wound swab",
        "organism": "Staphylococcus aureus",
        "antibiotic": "Cefoxitin",
        "result": "S",
        "specimen_date": "2026-12-10",
        "age_group": "5-14",
        "sex": "F",
        "patient_setting": "outpatient",
        "expected_flags": [],
    },
    {
        "facility": "Mbeya Regional Referral Hospital",
        "patient_name": "Test Patient Delta",
        "phone": "0600000104",
        "lab_number_synthetic": "SYN-MRRH-2026-004",
        "specimen": "Sputum",
        "organism": "Pseudomonas aeruginosa",
        "antibiotic": "Gentamicin",
        "result": "I",
        "specimen_date": "2026-12-11",
        "age_group": "15-49",
        "sex": "M",
        "patient_setting": "inpatient",
        "expected_flags": [],
    },
]

SW_XLSX_ROWS: list[dict[str, Any]] = [
    {
        "facility": "Kituo cha Afya Uyole",
        "patient_name": "Mgonjwa Mfano Moja",
        "phone": "+255700000201",
        "lab_number_synthetic": "SYN-UYO-2026-101",
        "specimen": "Mkojo",
        "organism": "Escherichia coli",
        "antibiotic": "Amoxicillin",
        "result": "R",
        "specimen_date": "2026-12-09",
        "age_group": "15-49",
        "sex": "F",
        "patient_setting": "outpatient",
        "expected_flags": [],
    },
    {
        "facility": "Kituo cha Afya Ruanda",
        "patient_name": "Mgonjwa Mfano Mbili",
        "phone": "0700000202",
        "lab_number_synthetic": "SYN-RUA-2026-102",
        "specimen": "Damu",
        "organism": "Klebsiella pneumoniae",
        "antibiotic": "Meropenem",
        "result": "S",
        "specimen_date": "2026-12-10",
        "age_group": "0-4",
        "sex": "M",
        "patient_setting": "inpatient",
        "expected_flags": [],
    },
    {
        "facility": "Kituo cha Afya Iyunga",
        "patient_name": "Mgonjwa Mfano Tatu",
        "phone": "0600000203",
        "lab_number_synthetic": "SYN-IYU-2026-103",
        "specimen": "Kidonda",
        "organism": "Staphylococcus aureus",
        "antibiotic": "Clindamycin",
        "result": "S",
        "specimen_date": "2026-12-12",
        "age_group": "50+",
        "sex": "F",
        "patient_setting": "outpatient",
        "expected_flags": [],
    },
]

EN_DOCX_ROWS: list[dict[str, Any]] = [
    {
        "facility": "Ruanda Health Centre",
        "patient_name": "Sample Patient Echo",
        "phone": "+255700000301",
        "lab_number_synthetic": "SYN-RUA-2026-201",
        "specimen": "Urine",
        "organism": "Escherichia coli",
        "antibiotic": "Ciprofloxacin",
        "result": "R",
        "specimen_date": "2026-12-11",
        "age_group": "15-49",
        "sex": "F",
        "patient_setting": "outpatient",
        "expected_flags": [],
    },
    {
        "facility": "Ruanda Health Centre",
        "patient_name": "Sample Patient Echo",
        "phone": "+255700000301",
        "lab_number_synthetic": "SYN-RUA-2026-201",
        "specimen": "Urine",
        "organism": "Escherichia coli",
        "antibiotic": "Ciprofloxacin",
        "result": "R",
        "specimen_date": "2026-12-11",
        "age_group": "15-49",
        "sex": "F",
        "patient_setting": "outpatient",
        "expected_flags": ["duplicate"],
    },
    {
        "facility": "Ruanda Health Centre",
        "patient_name": "Sample Patient Foxtrot",
        "phone": "0700000302",
        "lab_number_synthetic": "SYN-RUA-2026-202",
        "specimen": "Blood",
        "organism": "Klebsiella pneumoniae",
        "antibiotic": "Amikacin",
        "result": "X",
        "specimen_date": "2026-12-12",
        "age_group": "50+",
        "sex": "M",
        "patient_setting": "inpatient",
        "expected_flags": ["invalid_result"],
    },
]

EN_DIGITAL_PDF_ROWS: list[dict[str, Any]] = [
    {
        "facility": "Iyunga Health Centre",
        "patient_name": "Fixture Person Lima",
        "phone": "+255700000401",
        "lab_number_synthetic": "SYN-IYU-2026-301",
        "specimen": "Urine",
        "organism": "Escherichia coli",
        "antibiotic": "Nitrofurantoin",
        "result": "S",
        "specimen_date": "2026-12-10",
        "age_group": "15-49",
        "sex": "F",
        "patient_setting": "outpatient",
        "expected_flags": [],
    },
    {
        "facility": "Iyunga Health Centre",
        "patient_name": "Fixture Person Mike",
        "phone": "0600000402",
        "lab_number_synthetic": "SYN-IYU-2026-302",
        "specimen": "Blood",
        "organism": "Enterococcus faecalis",
        "antibiotic": "Vancomycin",
        "result": "S",
        "specimen_date": "2026-12-11",
        "age_group": "50+",
        "sex": "M",
        "patient_setting": "inpatient",
        "expected_flags": [],
    },
]

SW_SCANNED_PDF_ROWS: list[dict[str, Any]] = [
    {
        "facility": "Igawilo Health Centre",
        "patient_name": "Mgonjwa Jaribio Nne",
        "phone": "+255700000501",
        "lab_number_synthetic": "SYN-IGA-2026-401",
        "specimen": "Mkojo",
        "organism": "Proteus mirabilis",
        "antibiotic": "Ceftriaxone",
        "result": "R",
        "specimen_date": "2026-12-12",
        "age_group": "15-49",
        "sex": "F",
        "patient_setting": "outpatient",
        "expected_flags": [],
    },
]

EN_SCANNED_PNG_ROWS: list[dict[str, Any]] = [
    {
        "facility": "Uyole Health Centre",
        "patient_name": "Synthetic User November",
        "phone": "0700000601",
        "lab_number_synthetic": "SYN-UYO-2026-501",
        "specimen": "Wound swab",
        "organism": "Staphylococcus aureus",
        "antibiotic": "Erythromycin",
        "result": "I",
        "specimen_date": "2026-12-13",
        "age_group": "5-14",
        "sex": "M",
        "patient_setting": "outpatient",
        "expected_flags": [],
    },
]

SW_PHONE_JPG_ROWS: list[dict[str, Any]] = [
    {
        "facility": "Mbeya Regional Referral Hospital",
        "patient_name": "Mgonjwa Jaribio Tano",
        "phone": "+255600000701",
        "lab_number_synthetic": "SYN-MRRH-2026-601",
        "specimen": "Damu",
        "organism": "Klebsiella pneumoniae",
        "antibiotic": "Ciprofloxacin",
        "result": "R",
        "specimen_date": "2026-12-13",
        "age_group": "50+",
        "sex": "M",
        "patient_setting": "inpatient",
        "expected_flags": [],
    },
]


def _load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for font_name in FONT_CANDIDATES:
        try:
            return ImageFont.truetype(font_name, size=size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


def _extract_ground_truth_records(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    record_keys = (
        "facility",
        "specimen",
        "organism",
        "antibiotic",
        "result",
        "specimen_date",
        "age_group",
        "sex",
        "patient_setting",
        "lab_number_synthetic",
        "expected_flags",
    )
    return [{key: row[key] for key in record_keys} for row in rows]


def _extract_planted_pii(rows: list[dict[str, Any]]) -> list[dict[str, str]]:
    seen: set[tuple[str, str]] = set()
    entries: list[dict[str, str]] = []
    field_map = (
        ("person", "patient_name"),
        ("phone", "phone"),
        ("lab_number", "lab_number_synthetic"),
    )
    for row in rows:
        for category, field in field_map:
            value = str(row[field])
            key = (category, value)
            if key not in seen:
                seen.add(key)
                entries.append({"category": category, "value": value})
    return entries


def _add_speckle_noise(image: Image.Image, rng: random.Random, density: float) -> Image.Image:
    noisy = image.copy()
    pixels = noisy.load()
    width, height = noisy.size
    count = int(width * height * density)
    for _ in range(count):
        x = rng.randrange(width)
        y = rng.randrange(height)
        shade = rng.randint(150, 215)
        pixels[x, y] = (shade, shade, shade)
    return noisy


def _apply_lighting_gradient(image: Image.Image, rng: random.Random) -> Image.Image:
    width, height = image.size
    shaded = Image.new("RGB", (width, height), (240, 236, 226))
    src_pixels = image.load()
    dst_pixels = shaded.load()
    for y in range(height):
        v_factor = 1.0 - 0.14 * (y / max(1, height - 1))
        for x in range(width):
            h_factor = 1.0 - 0.08 * (x / max(1, width - 1))
            jitter = rng.uniform(-0.015, 0.015)
            factor = max(0.75, min(1.02, v_factor * h_factor + jitter))
            r, g, b = src_pixels[x, y]
            dst_pixels[x, y] = (
                int(min(255, max(0, r * factor))),
                int(min(255, max(0, g * factor))),
                int(min(255, max(0, b * factor))),
            )
    return shaded


def _draw_slip_image(
    *,
    size: tuple[int, int],
    title: str,
    subtitle: str,
    fields: list[tuple[str, str]],
    bg_color: tuple[int, int, int],
) -> Image.Image:
    width, height = size
    image = Image.new("RGB", size, bg_color)
    draw = ImageDraw.Draw(image)
    title_font = _load_font(34)
    subtitle_font = _load_font(22)
    label_font = _load_font(26)
    footer_font = _load_font(18)

    margin = 48
    draw.rectangle((margin, margin, width - margin, height - margin), outline=(45, 55, 72), width=3)
    draw.rectangle(
        (margin + 3, margin + 3, width - margin - 3, margin + 125),
        fill=(228, 235, 245),
    )
    draw.text((margin + 28, margin + 22), title, fill=(17, 24, 39), font=title_font)
    draw.text((margin + 28, margin + 74), subtitle, fill=(55, 65, 81), font=subtitle_font)

    y = margin + 160
    line_step = max(46, (height - y - margin - 70) // max(1, len(fields)))
    for label, value in fields:
        draw.text((margin + 32, y), f"{label}:", fill=(31, 41, 55), font=label_font)
        draw.text((margin + 340, y), value, fill=(17, 24, 39), font=label_font)
        draw.line((margin + 32, y + 38, width - margin - 32, y + 38), fill=(195, 200, 210), width=1)
        y += line_step

    draw.text(
        (margin + 28, height - margin - 40),
        "SYNTHETIC TEST FIXTURE - ZERO REAL PATIENT DATA",
        fill=(107, 114, 128),
        font=footer_font,
    )
    return image


def _write_en_csv(path: Path) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(ENGLISH_CSV_HEADERS)
        for row in EN_CSV_ROWS:
            writer.writerow(
                [
                    row["facility"],
                    row["patient_name"],
                    row["phone"],
                    row["lab_number_synthetic"],
                    row["specimen"],
                    row["organism"],
                    row["antibiotic"],
                    row["result"],
                    row["specimen_date"],
                    row["age_group"],
                    row["sex"],
                    row["patient_setting"],
                ]
            )


def _write_sw_xlsx(path: Path) -> None:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Ripoti_Wiki"
    sheet.append(SWAHILI_XLSX_HEADERS)
    for row in SW_XLSX_ROWS:
        sheet.append(
            [
                row["facility"],
                row["patient_name"],
                row["phone"],
                row["lab_number_synthetic"],
                row["specimen"],
                row["organism"],
                row["antibiotic"],
                row["result"],
                row["specimen_date"],
                row["age_group"],
                row["sex"],
                row["patient_setting"],
            ]
        )
    workbook.save(path)


def _write_en_docx(path: Path) -> None:
    doc = Document()
    doc.add_heading("Mbeya AMR Culture Lab Slips (Synthetic)", level=1)
    doc.add_paragraph("Weekly submission containing synthetic culture and susceptibility slips.")
    for index, row in enumerate(EN_DOCX_ROWS, start=1):
        doc.add_heading(f"Culture Slip #{index}", level=2)
        table = doc.add_table(rows=0, cols=2)
        pairs = [
            ("Facility", row["facility"]),
            ("Patient Name", row["patient_name"]),
            ("Phone", row["phone"]),
            ("Lab No", row["lab_number_synthetic"]),
            ("Specimen", row["specimen"]),
            ("Organism", row["organism"]),
            ("Antibiotic", row["antibiotic"]),
            ("Result", row["result"]),
            ("Specimen Date", row["specimen_date"]),
            ("Age Group", row["age_group"]),
            ("Sex", row["sex"]),
            ("Patient Setting", row["patient_setting"]),
        ]
        for label, value in pairs:
            cells = table.add_row().cells
            cells[0].text = label
            cells[1].text = str(value)
        doc.add_paragraph("")
    doc.save(path)


def _write_en_digital_pdf(path: Path) -> None:
    pdf = canvas.Canvas(str(path), pagesize=A4, invariant=1)
    width, height = A4
    y = height - 60

    pdf.setFont("Helvetica-Bold", 15)
    pdf.drawString(50, y, "AfyaCity Synthetic Digital AMR Lab Report (EN)")
    y -= 22
    pdf.setFont("Helvetica", 10)
    pdf.drawString(50, y, "Facility: Iyunga Health Centre | Week Starting: 2026-12-07")
    y -= 28

    for index, row in enumerate(EN_DIGITAL_PDF_ROWS, start=1):
        pdf.setFont("Helvetica-Bold", 12)
        pdf.drawString(50, y, f"Isolate Record #{index}")
        y -= 18
        pdf.setFont("Helvetica", 10)
        lines = [
            f"Facility: {row['facility']}",
            f"Patient Name: {row['patient_name']} | Phone: {row['phone']}",
            f"Lab No: {row['lab_number_synthetic']} | Specimen Date: {row['specimen_date']}",
            f"Specimen: {row['specimen']} | Organism: {row['organism']}",
            f"Antibiotic: {row['antibiotic']} | Result: {row['result']}",
            (
                f"Age Group: {row['age_group']} | Sex: {row['sex']} | "
                f"Patient Setting: {row['patient_setting']}"
            ),
        ]
        for line in lines:
            pdf.drawString(62, y, line)
            y -= 15
        y -= 16

    pdf.setFont("Helvetica-Oblique", 9)
    pdf.drawString(50, 48, "SYNTHETIC TEST FIXTURE - ZERO REAL PATIENT DATA")
    pdf.showPage()
    pdf.save()


def _write_sw_scanned_pdf(path: Path, rng: random.Random) -> None:
    row = SW_SCANNED_PDF_ROWS[0]
    fields = [
        ("Kituo", row["facility"]),
        ("Jina la Mgonjwa", row["patient_name"]),
        ("Simu", row["phone"]),
        ("Namba ya Maabara", row["lab_number_synthetic"]),
        ("Sampuli", row["specimen"]),
        ("Bakteria", row["organism"]),
        ("Dawa", row["antibiotic"]),
        ("Matokeo", row["result"]),
        ("Tarehe", row["specimen_date"]),
        ("Kundi la Umri", row["age_group"]),
        ("Jinsia", row["sex"]),
        ("Hali ya Mgonjwa", row["patient_setting"]),
    ]
    image = _draw_slip_image(
        size=(1200, 1600),
        title="FOMU YA MATOKEO YA MAABARA (AMR)",
        subtitle="Nakala Iliyoskaniwa - Data ya Majaribio",
        fields=fields,
        bg_color=(248, 247, 242),
    )
    rotated = image.rotate(1.5, resample=Image.Resampling.BICUBIC, fillcolor=(232, 232, 228))
    noisy = _add_speckle_noise(rotated, rng, density=0.012)

    buffer = io.BytesIO()
    noisy.save(buffer, format="PNG")
    buffer.seek(0)

    # Embed strictly as a raster image with zero PDF text objects so OCR is exercised.
    pdf = canvas.Canvas(str(path), pagesize=A4, invariant=1)
    page_width, page_height = A4
    pdf.drawImage(
        ImageReader(buffer),
        0,
        0,
        width=page_width,
        height=page_height,
        preserveAspectRatio=True,
        anchor="c",
    )
    pdf.showPage()
    pdf.save()


def _write_en_scanned_png(path: Path, rng: random.Random) -> None:
    row = EN_SCANNED_PNG_ROWS[0]
    fields = [
        ("Facility", row["facility"]),
        ("Patient Name", row["patient_name"]),
        ("Phone", row["phone"]),
        ("Lab No", row["lab_number_synthetic"]),
        ("Specimen", row["specimen"]),
        ("Organism", row["organism"]),
        ("Antibiotic", row["antibiotic"]),
        ("Result", row["result"]),
        ("Specimen Date", row["specimen_date"]),
        ("Age / Sex", f"{row['age_group']} / {row['sex']}"),
    ]
    image = _draw_slip_image(
        size=(1000, 700),
        title="MICROBIOLOGY CULTURE SLIP (SCAN)",
        subtitle="Antimicrobial Susceptibility - Synthetic Report",
        fields=fields,
        bg_color=(250, 249, 246),
    )
    rotated = image.rotate(0.8, resample=Image.Resampling.BICUBIC, fillcolor=(236, 236, 234))
    noisy = _add_speckle_noise(rotated, rng, density=0.008)
    noisy.save(path, format="PNG")


def _write_sw_phone_jpg(path: Path, rng: random.Random) -> None:
    row = SW_PHONE_JPG_ROWS[0]
    fields = [
        ("Kituo", row["facility"]),
        ("Jina la Mgonjwa", row["patient_name"]),
        ("Simu", row["phone"]),
        ("Namba ya Maabara", row["lab_number_synthetic"]),
        ("Sampuli", row["specimen"]),
        ("Bakteria", row["organism"]),
        ("Dawa", row["antibiotic"]),
        ("Matokeo", row["result"]),
        ("Tarehe", row["specimen_date"]),
        ("Kundi / Jinsia", f"{row['age_group']} / {row['sex']}"),
    ]
    slip = _draw_slip_image(
        size=(960, 680),
        title="RIPOTI YA MAABARA (PICHA YA SIMU)",
        subtitle="Kipimo cha Ukinzani wa Dawa - Mfano",
        fields=fields,
        bg_color=(247, 244, 236),
    )
    desk = Image.new("RGB", (1100, 800), (118, 99, 82))
    desk.paste(slip, (70, 60))
    rotated = desk.rotate(-2.2, resample=Image.Resampling.BICUBIC, fillcolor=(102, 86, 72))
    lit = _apply_lighting_gradient(rotated, rng)
    lit.save(path, format="JPEG", quality=82)


def generate_synthetic_fixtures(output_dir: Path = DEFAULT_OUTPUT_DIR) -> dict[str, Any]:
    reports_dir = output_dir / "reports"
    reports_dir.mkdir(parents=True, exist_ok=True)
    rng = random.Random(FIXED_SEED)

    _write_en_csv(reports_dir / "en_weekly_table.csv")
    _write_sw_xlsx(reports_dir / "sw_weekly_table.xlsx")
    _write_en_docx(reports_dir / "en_culture_slips.docx")
    _write_en_digital_pdf(reports_dir / "en_digital_report.pdf")
    _write_sw_scanned_pdf(reports_dir / "sw_scanned_report.pdf", rng)
    _write_en_scanned_png(reports_dir / "en_scanned_slip.png", rng)
    _write_sw_phone_jpg(reports_dir / "sw_phone_photo_slip.jpg", rng)

    report_specs = [
        ("en_weekly_table.csv", "csv", "en", False, EN_CSV_ROWS),
        ("sw_weekly_table.xlsx", "xlsx", "sw", False, SW_XLSX_ROWS),
        ("en_culture_slips.docx", "docx", "en", False, EN_DOCX_ROWS),
        ("en_digital_report.pdf", "pdf", "en", False, EN_DIGITAL_PDF_ROWS),
        ("sw_scanned_report.pdf", "pdf", "sw", True, SW_SCANNED_PDF_ROWS),
        ("en_scanned_slip.png", "png", "en", True, EN_SCANNED_PNG_ROWS),
        ("sw_phone_photo_slip.jpg", "jpg", "sw", True, SW_PHONE_JPG_ROWS),
    ]

    reports_manifest: list[dict[str, Any]] = []
    all_planted_pii: set[str] = set()
    for filename, file_format, language, requires_ocr, rows in report_specs:
        planted_pii = _extract_planted_pii(rows)
        for item in planted_pii:
            all_planted_pii.add(item["value"])
        reports_manifest.append(
            {
                "filename": filename,
                "relative_path": f"reports/{filename}",
                "format": file_format,
                "language": language,
                "requires_ocr": requires_ocr,
                "planted_pii": planted_pii,
                "records": _extract_ground_truth_records(rows),
            }
        )

    ground_truth: dict[str, Any] = {
        "schema_version": "1.0",
        "report_type": "amr_culture",
        "synthetic_only": True,
        "reports": reports_manifest,
        "planted_pii": sorted(all_planted_pii),
    }

    gt_path = output_dir / "ground_truth.json"
    serialized = json.dumps(ground_truth, indent=2, sort_keys=True) + "\n"
    gt_path.write_text(serialized, encoding="utf-8", newline="\n")
    return ground_truth


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Generate synthetic multi-format EN/SW AMR lab report fixtures."
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help="Target directory for reports/ and ground_truth.json.",
    )
    args = parser.parse_args(argv)
    generate_synthetic_fixtures(args.output_dir)


if __name__ == "__main__":
    main()
