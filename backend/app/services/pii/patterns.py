import re

REDACTED_PERSON_TOKEN = "[REDACTED_PERSON]"
REDACTED_PHONE_TOKEN = "[REDACTED_PHONE]"
REDACTED_EMAIL_TOKEN = "[REDACTED_EMAIL]"
REDACTED_ID_TOKEN = "[REDACTED_ID]"
REDACTED_ADDRESS_TOKEN = "[REDACTED_ADDRESS]"

PROTECTED_TOKEN_RE = re.compile(
    r"\[(?:LAB_HASH:[0-9a-f]{64}|REDACTED_(?:PERSON|PHONE|EMAIL|ID|ADDRESS))\]"
)

PII_CATEGORY_ORDER: tuple[str, ...] = (
    "person",
    "phone",
    "lab_number",
    "email",
    "id_number",
    "address",
)

PII_CANONICAL_TO_CATEGORY: dict[str, str] = {
    "patient_name": "person",
    "phone": "phone",
    "lab_number": "lab_number",
    "email": "email",
    "id_number": "id_number",
    "address": "address",
}

PII_CATEGORY_TO_TOKEN: dict[str, str] = {
    "person": REDACTED_PERSON_TOKEN,
    "phone": REDACTED_PHONE_TOKEN,
    "email": REDACTED_EMAIL_TOKEN,
    "id_number": REDACTED_ID_TOKEN,
    "address": REDACTED_ADDRESS_TOKEN,
}

EXTRA_PII_HEADER_ALIASES: dict[str, str] = {
    "specimen number": "lab_number",
    "sample number": "lab_number",
    "patient number": "lab_number",
    "patients name": "patient_name",
    "insurance number": "id_number",
    "mrn": "lab_number",
    "medical record no": "lab_number",
    "medical record number": "lab_number",
    "opd no": "lab_number",
    "opd number": "lab_number",
    "ipd no": "lab_number",
    "ipd number": "lab_number",
    "reg no": "lab_number",
    "registration no": "lab_number",
    "registration number": "lab_number",
    "card no": "lab_number",
    "card number": "lab_number",
    "ctc no": "lab_number",
    "namba ya usajili": "lab_number",
    "namba ya kadi": "lab_number",
    "next of kin": "patient_name",
    "guardian": "patient_name",
    "guardian name": "patient_name",
    "mlezi": "patient_name",
    "ndugu wa karibu": "patient_name",
    "jina kamili": "patient_name",
    "mobile no": "phone",
    "mobile number": "phone",
    "contact no": "phone",
    "contact number": "phone",
    "mawasiliano": "phone",
    "baruapepe": "email",
    "nida no": "id_number",
    "nida number": "id_number",
    "nhif no": "id_number",
    "nhif number": "id_number",
    "id no": "id_number",
    "insurance no": "id_number",
    "namba ya kitambulisho": "id_number",
    "namba ya bima": "id_number",
    "passport": "id_number",
    "passport no": "id_number",
    "pasipoti": "id_number",
    "voter id": "id_number",
    "home address": "address",
    "postal address": "address",
    "physical address": "address",
    "street address": "address",
    "mtaa": "address",
    "kijiji": "address",
    "kitongoji": "address",
}

CLINICAL_CANONICAL_FIELDS: frozenset[str] = frozenset(
    {
        "facility",
        "specimen",
        "organism",
        "antibiotic",
        "result",
        "specimen_date",
        "age_group",
        "sex",
        "patient_setting",
    }
)

NULL_VALUE_SENTINELS: frozenset[str] = frozenset(
    {
        "",
        "-",
        "--",
        "---",
        "n/a",
        "na",
        "none",
        "nil",
        "null",
        "unknown",
        "hakuna",
        "haijulikani",
    }
)


def _alternation(phrases: tuple[str, ...]) -> str:
    ordered = sorted(phrases, key=len, reverse=True)
    return "|".join(re.escape(item).replace(r"\ ", r"[ \t]+") for item in ordered)


LAB_NUMBER_LABELS: tuple[str, ...] = (
    "Namba ya Maabara",
    "Namba ya Sampuli",
    "Namba ya Mgonjwa",
    "Namba ya Usajili",
    "Namba ya Faili",
    "Namba ya Kadi",
    "Medical Record Number",
    "Medical Record No",
    "Registration Number",
    "Registration No",
    "Specimen Number",
    "Specimen No",
    "Specimen ID",
    "Sample Number",
    "Sample No",
    "Sample ID",
    "Patient Number",
    "Patient No",
    "Patient ID",
    "File Number",
    "File No",
    "Lab Number",
    "Lab No",
    "Lab ID",
    "Lab Ref",
    "Card Number",
    "Card No",
    "OPD Number",
    "OPD No",
    "IPD Number",
    "IPD No",
    "Reg No",
    "CTC No",
    "MRN",
)

LAB_HASH_SIGN_LABELS: tuple[str, ...] = (
    "Specimen",
    "Patient",
    "Sample",
    "File",
    "Card",
    "Lab",
)

STRICT_PERSON_LABELS: tuple[str, ...] = (
    "Jina la Mgonjwa",
    "Jina Kamili",
    "Ndugu wa Karibu",
    "Patient's Name",
    "Patients Name",
    "Patient Name",
    "Guardian Name",
    "Next of Kin",
    "Full Name",
    "Guardian",
    "Mlezi",
)

UNAMBIGUOUS_SPACE_PERSON_LABELS: tuple[str, ...] = (
    "Jina la Mgonjwa",
    "Jina Kamili",
    "Patient's Name",
    "Patients Name",
    "Patient Name",
    "Full Name",
)

ANCHORED_PERSON_LABELS: tuple[str, ...] = (
    "Patient",
    "Mgonjwa",
    "Name",
    "Jina",
)

PHONE_LABELS: tuple[str, ...] = (
    "Simu ya Mgonjwa",
    "Namba ya Simu",
    "Contact Number",
    "Phone Number",
    "Mobile Number",
    "Contact No",
    "Phone No",
    "Mobile No",
    "Telephone",
    "Mawasiliano",
    "Contact",
    "Mobile",
    "Phone",
    "Simu",
    "Tel",
)

EMAIL_LABELS: tuple[str, ...] = (
    "Email Address",
    "Barua pepe",
    "Baruapepe",
    "E-mail",
    "Email",
)

ID_NUMBER_LABELS: tuple[str, ...] = (
    "Namba ya Kitambulisho",
    "Namba ya NIDA",
    "Namba ya NHIF",
    "Namba ya Bima",
    "Insurance Number",
    "Insurance No",
    "Insurance ID",
    "National ID",
    "Passport No",
    "ID Number",
    "NIDA Number",
    "NHIF Number",
    "NIDA No",
    "NHIF No",
    "Voter ID",
    "Kitambulisho",
    "Passport",
    "Pasipoti",
    "ID No",
    "NIDA",
    "NHIF",
)

ADDRESS_LABELS: tuple[str, ...] = (
    "Residential Address",
    "Physical Address",
    "Postal Address",
    "Street Address",
    "Home Address",
    "Residence",
    "Address",
    "Kitongoji",
    "Makazi",
    "Anuani",
    "Anwani",
    "Kijiji",
    "Mtaa",
)

CLINICAL_SEGMENT_LABELS: tuple[str, ...] = (
    "Mazingira ya Mgonjwa",
    "Hali ya Mgonjwa",
    "Tarehe ya Sampuli",
    "Tarehe ya Kipimo",
    "Aina ya Sampuli",
    "Jina la Kituo",
    "Kituo cha Afya",
    "Kundi la Umri",
    "Patient Setting",
    "Admission Status",
    "Collection Date",
    "Facility Name",
    "Health Facility",
    "Specimen Date",
    "Specimen Type",
    "Sample Date",
    "Sample Type",
    "Report Date",
    "Test Date",
    "Week Starting",
    "AST Result",
    "Age Group",
    "Ward Type",
    "Susceptibility",
    "Interpretation",
    "Antimicrobial",
    "Antibiotiki",
    "Antibiotic",
    "Organism",
    "Pathogen",
    "Bacteria",
    "Bakteria",
    "Hospitali",
    "Hospital",
    "Facility",
    "Specimen",
    "Vimelea",
    "Sampuli",
    "Matokeo",
    "Isolate",
    "Setting",
    "Clinic",
    "Kituo",
    "Sample",
    "Result",
    "Majibu",
    "Tarehe",
    "Gender",
    "Jinsia",
    "Drug",
    "Dawa",
    "Agent",
    "Date",
    "Umri",
    "Age",
    "Sex",
    "AST",
    "SIR",
)

ALL_BOUNDARY_LABELS: tuple[str, ...] = (
    LAB_NUMBER_LABELS
    + STRICT_PERSON_LABELS
    + ANCHORED_PERSON_LABELS
    + PHONE_LABELS
    + EMAIL_LABELS
    + ID_NUMBER_LABELS
    + ADDRESS_LABELS
    + CLINICAL_SEGMENT_LABELS
)

_BOUNDARY_LABEL_ALT = _alternation(ALL_BOUNDARY_LABELS)
_LABEL_SEP = r"(?:[ \t]*\.?[ \t]*[:=][ \t]*|[ \t]+-[ \t]+|[ \t]*\.[ \t]+)"
_NEXT_STOP_BODY = (
    rf"[ \t]*[|;\r\n]|"
    rf"[ \t]*(?:[,:/\(\[\-][ \t]*)?\[(?:LAB_HASH:|REDACTED_)|"
    rf"(?:[ \t]+[\(\[/]?|[ \t]*[,/\(])[ \t]*(?:{_BOUNDARY_LABEL_ALT})"
    rf"(?:[ \t]*\.?[ \t]*[:=#]|[ \t]+-[ \t]+)|"
    rf"$"
)
_NEXT_LABEL_STOP = rf"(?={_NEXT_STOP_BODY})"
_TRAILING_NOISE_NEXT_STOP = rf"(?=[ \t]*[\]\}}\)]*(?:{_NEXT_STOP_BODY}))"
_LAB_TRAILING_STOP = (
    rf"(?=[ \t]*[\]\}}\)]*(?:[ \t]+(?:and|or|na|for|from|with|kwa)\b|{_NEXT_STOP_BODY}))"
)

_LAB_LABEL_ALT = _alternation(LAB_NUMBER_LABELS)
LAB_NUMBER_LABEL_RE = re.compile(
    rf"(?P<prefix>"
    rf"(?:\b(?:{_LAB_LABEL_ALT})(?:[ \t]*\.?[ \t]*[:=#][ \t]*|[ \t]+-[ \t]+|[ \t]*\.[ \t]+))"
    rf"|(?:\b(?:{_alternation(LAB_HASH_SIGN_LABELS)})[ \t]*#[ \t]*[:=\-]?[ \t]*)"
    rf")"
    rf"(?P<value>[^\r\n|;]+?)"
    rf"{_LAB_TRAILING_STOP}",
    re.IGNORECASE,
)

# Space-only lab labels require a digit-bearing ID token so prose stays intact.
SPACE_LAB_NUMBER_LABEL_RE = re.compile(
    rf"(?P<prefix>\b(?:{_LAB_LABEL_ALT})[ \t]+)"
    rf"(?P<value>(?=[A-Za-z0-9\-/_]*\d)[A-Za-z0-9][A-Za-z0-9\-/_]*)"
    rf"{_LAB_TRAILING_STOP}",
    re.IGNORECASE,
)

EMAIL_LABEL_RE = re.compile(
    rf"(?P<prefix>\b(?:{_alternation(EMAIL_LABELS)}){_LABEL_SEP})"
    rf"(?P<value>[^\r\n|;]+?)"
    rf"{_TRAILING_NOISE_NEXT_STOP}",
    re.IGNORECASE,
)

PHONE_LABEL_RE = re.compile(
    rf"(?P<prefix>\b(?:{_alternation(PHONE_LABELS)})"
    rf"(?:[ \t]*\.?[ \t]*[:=][ \t]*|[ \t]+-[ \t]+|[ \t]*\.[ \t]+|[ \t]+(?=[+\d(])))"
    rf"(?P<value>[^\r\n|;]+?)"
    rf"{_TRAILING_NOISE_NEXT_STOP}",
    re.IGNORECASE,
)

ID_NUMBER_LABEL_RE = re.compile(
    rf"(?P<prefix>\b(?:{_alternation(ID_NUMBER_LABELS)})"
    rf"(?:[ \t]*\.?[ \t]*[:=#][ \t]*|[ \t]+-[ \t]+|[ \t]*\.[ \t]+))"
    rf"(?P<value>[^\r\n|;]+?)"
    rf"{_TRAILING_NOISE_NEXT_STOP}",
    re.IGNORECASE,
)

ADDRESS_LABEL_RE = re.compile(
    rf"(?P<prefix>\b(?P<label>{_alternation(ADDRESS_LABELS)}){_LABEL_SEP})"
    rf"(?P<value>[^\r\n|;]+?)"
    rf"{_TRAILING_NOISE_NEXT_STOP}",
    re.IGNORECASE,
)

STRICT_PERSON_LABEL_RE = re.compile(
    rf"(?P<prefix>"
    rf"(?:\b(?:{_alternation(STRICT_PERSON_LABELS)}){_LABEL_SEP})"
    rf"|(?:\b(?:{_alternation(UNAMBIGUOUS_SPACE_PERSON_LABELS)})[ \t]+(?=(?-i:[A-Z])))"
    rf")"
    rf"(?P<value>[^\r\n|;]+?)"
    rf"{_TRAILING_NOISE_NEXT_STOP}",
    re.IGNORECASE,
)

# Compound non-PII labels (e.g. "Facility Name:", "Hali ya Mgonjwa:") are guarded in scrubber.
ANCHORED_PERSON_LABEL_RE = re.compile(
    rf"(?P<prefix>\b(?P<label>{_alternation(ANCHORED_PERSON_LABELS)}){_LABEL_SEP})"
    rf"(?P<value>[^\r\n|;]+?)"
    rf"{_TRAILING_NOISE_NEXT_STOP}",
    re.IGNORECASE,
)

NON_PERSON_NAME_PREFIXES: frozenset[str] = frozenset(
    {
        "facility",
        "hospital",
        "hospitali",
        "clinic",
        "kliniki",
        "health",
        "centre",
        "center",
        "kituo",
        "organism",
        "pathogen",
        "bacteria",
        "bakteria",
        "antibiotic",
        "antimicrobial",
        "drug",
        "agent",
        "specimen",
        "sample",
        "test",
        "report",
        "file",
        "sheet",
        "site",
        "ward",
        "lab",
        "laboratory",
        "department",
        "unit",
        "section",
        "brand",
        "generic",
        "device",
        "method",
        "panel",
        "district",
        "region",
        "city",
    }
)

SWAHILI_POSSESSIVE_PREFIXES: frozenset[str] = frozenset(
    {"ya", "la", "wa", "cha", "za", "kwa"}
)

NON_PATIENT_ADDRESS_PREFIXES: frozenset[str] = frozenset(
    {
        "email",
        "e-mail",
        "facility",
        "hospital",
        "hospitali",
        "clinic",
        "kliniki",
        "kituo",
        "lab",
        "laboratory",
        "office",
        "work",
        "ip",
        "mac",
        "web",
        "url",
        "server",
        "return",
        "sender",
    }
)

NORMALIZED_BOUNDARY_LABELS: frozenset[str] = frozenset(
    label.lower() for label in ALL_BOUNDARY_LABELS
)

UNLABELLED_LAB_ID_RE = re.compile(
    r"(?<![A-Za-z0-9_/\-])"
    r"(?:"
    r"SYN[-/][A-Z0-9]{2,12}[-/]\d{4}[-/]\d{2,6}"
    r"|(?:LAB|SPEC|SMP|MRN|OPD|IPD|PAT|FILE)[-/](?:\d{4}[-/])?[A-Z0-9]{2,12}(?:[-/][A-Z0-9]{1,8})?"
    r"|(?-i:[A-Z]{2,6})[-/](?:19|20)\d{2}[-/]\d{2,6}"
    r")"
    r"(?![A-Za-z0-9_/\-])",
    re.IGNORECASE,
)

UNLABELLED_EMAIL_RE = re.compile(
    r"(?<![A-Za-z0-9._%+\-])"
    r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}"
    r"(?![A-Za-z0-9._%+\-])"
)

# Horizontal whitespace only; allows bounded OCR spacing and up to two 'O'->'0' substitutions.
UNLABELLED_TZ_PHONE_RE = re.compile(
    r"(?<![\dA-Za-z])"
    r"(?:"
    r"(?:\(\+255\)|(?:\+|[0O]{2})?255)"
    r"(?:[ \t.\-]{0,3}(?:\([0O]\)|[0O])?[ \t.\-]{0,3})"
    r"(?:\([67][\dO]{2}\)|[67](?:[ \t.\-]{0,3}[\dO]){2})"
    r"(?:[ \t.\-]{0,3}[\dO]){6}"
    r"|(?:\(\+255\)|(?:\+|[0O]{2})255)[ \t.\-]{0,3}2[2-8](?:[ \t.\-]{0,3}[\dO]){7}"
    r"|\([0O][67][\dO]{1,2}\)(?:[ \t.\-]{0,3}[\dO]){6,7}"
    r"|[0O][67](?:[ \t.\-]{0,3}[\dO]){8}"
    r")"
    r"(?![\dA-Za-z])"
)

UNLABELLED_NIDA_RE = re.compile(
    r"(?<![\dA-Za-z])"
    r"(?:19|20)\d{6}[ \t\-]?\d{5}[ \t\-]?\d{5}[ \t\-]?\d{2}"
    r"(?![\dA-Za-z])"
)

UNLABELLED_NHIF_RE = re.compile(
    r"\b(?:NHIF|NIDA)[ \t]*[\-/#][ \t]*(?=(?:[A-Za-z\-/]*\d){3})[A-Z0-9]+(?:[\-/][A-Z0-9]+)*\b"
    r"|\b(?:NHIF|NIDA)[ \t]+(?=(?:[A-Za-z\-/]*\d){4})[A-Z0-9]+(?:[\-/][A-Z0-9]+)*\b",
    re.IGNORECASE,
)

UNLABELLED_PO_BOX_RE = re.compile(
    r"\b(?:P\.?[ \t]*O\.?[ \t]*Box|S\.?[ \t]*L\.?[ \t]*P\.?)[ \t]*[:#\-]?[ \t]*\d{1,6}"
    r"(?:[ \t]*,[ \t]*[A-Za-z][A-Za-z \t\-]{1,40})?",
    re.IGNORECASE,
)

_TITLED_NAME_PART = r"(?:[A-Z]\.|[A-Z][A-Za-z'’\-]{1,})"
NAME_PARTICLE_WORDS: frozenset[str] = frozenset({"bin", "binti", "bt"})

TITLED_PERSON_RE = re.compile(
    rf"\b(?:Mr|Mrs|Ms|Miss|Mx|Dr|Prof|Bi|Bw|Bwana|Bibi|Ndugu)\.?"
    rf"[ \t]+{_TITLED_NAME_PART}"
    rf"(?:[ \t]+(?:(?:bin|binti|bt\.?)[ \t]+)?{_TITLED_NAME_PART}){{0,3}}(?![A-Za-z])"
)

_TITLE_WORD = r"[A-Z](?:[a-z]+|['’][A-Z][a-z]+)(?:-[A-Z]?[a-z]+)*"
_TITLE_OR_INITIAL = rf"(?:{_TITLE_WORD}|[A-Z]\.)"
TITLE_CASE_RUN_RE = re.compile(
    rf"\b{_TITLE_OR_INITIAL}"
    rf"(?:[ \t]+(?:(?:bin|binti|bt\.?)[ \t]+)?{_TITLE_OR_INITIAL}){{1,5}}(?![A-Za-z])"
)

_UPPER_WORD = r"[A-Z]{3,}(?:-[A-Z]{2,})?"
ALL_CAPS_RUN_RE = re.compile(rf"\b{_UPPER_WORD}(?:[ \t]+{_UPPER_WORD}){{1,3}}\b")

FACILITY_NOUN_TERMS: frozenset[str] = frozenset(
    {
        "hospital",
        "hospitali",
        "clinic",
        "kliniki",
        "dispensary",
        "zahanati",
        "centre",
        "center",
        "kituo",
        "referral",
        "rufaa",
    }
)

FACILITY_MODIFIER_TERMS: frozenset[str] = frozenset(
    {
        "health",
        "district",
        "regional",
        "zonal",
        "municipal",
        "city",
        "council",
        "referral",
        "mission",
        "memorial",
        "general",
        "teaching",
        "specialized",
        "national",
    }
)

FACILITY_HINT_TERMS: frozenset[str] = FACILITY_NOUN_TERMS | frozenset(
    {
        "zonal",
        "regional",
        "mbeya",
    }
)

ALL_CAPS_NON_NAME_WORDS: frozenset[str] = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "from",
        "after",
        "before",
        "not",
        "none",
        "nil",
        "yes",
        "unknown",
        "test",
        "fixture",
        "synthetic",
        "sample",
        "department",
        "ministry",
        "section",
        "unit",
        "surveillance",
        "confidential",
        "medical",
        "clinical",
        "hours",
        "days",
        "total",
        "count",
        "status",
        "notes",
        "comment",
        "comments",
        "remarks",
        "final",
        "preliminary",
        "routine",
        "urgent",
        "normal",
        "abnormal",
        "stain",
        "smear",
        "gram",
        "rods",
        "cocci",
        "bacilli",
        "microscopy",
        "mixed",
        "flora",
        "heavy",
        "scanty",
        "moderate",
        "isolated",
        "detected",
        "seen",
        "present",
        "absent",
        "high",
        "low",
        "midstream",
        "clean",
        "catch",
        "deep",
        "aspirate",
        "biopsy",
        "abscess",
        "patient",
        "patients",
        "mgonjwa",
        "wagonjwa",
        "hakuna",
        "ndio",
        "hapana",
        "kwa",
        "vya",
        "mwa",
    }
)

CLINICAL_AND_FACILITY_ALLOWLIST: frozenset[str] = frozenset(
    {
        "mbeya",
        "zonal",
        "regional",
        "referral",
        "hospital",
        "hospitali",
        "health",
        "centre",
        "center",
        "kituo",
        "afya",
        "dispensary",
        "zahanati",
        "clinic",
        "kliniki",
        "rufaa",
        "kanda",
        "mkoa",
        "igawilo",
        "iyunga",
        "ruanda",
        "uyole",
        "forest",
        "sisimba",
        "mwakibete",
        "ilomba",
        "isanga",
        "ilemi",
        "nzovwe",
        "iganzo",
        "itende",
        "mwansekwa",
        "mwasanga",
        "maanga",
        "sinde",
        "nsalaga",
        "iwambi",
        "tanzania",
        "city",
        "council",
        "district",
        "ward",
        "facility",
        "escherichia",
        "coli",
        "klebsiella",
        "pneumoniae",
        "oxytoca",
        "staphylococcus",
        "aureus",
        "epidermidis",
        "saprophyticus",
        "pseudomonas",
        "aeruginosa",
        "proteus",
        "mirabilis",
        "vulgaris",
        "enterococcus",
        "faecalis",
        "faecium",
        "acinetobacter",
        "baumannii",
        "streptococcus",
        "pyogenes",
        "agalactiae",
        "salmonella",
        "typhi",
        "enterica",
        "shigella",
        "flexneri",
        "sonnei",
        "enterobacter",
        "cloacae",
        "aerogenes",
        "citrobacter",
        "freundii",
        "serratia",
        "marcescens",
        "morganella",
        "morganii",
        "haemophilus",
        "influenzae",
        "neisseria",
        "gonorrhoeae",
        "meningitidis",
        "vibrio",
        "cholerae",
        "candida",
        "albicans",
        "mycobacterium",
        "tuberculosis",
        "campylobacter",
        "jejuni",
        "coagulase",
        "negative",
        "mrsa",
        "mssa",
        "esbl",
        "spp",
        "ciprofloxacin",
        "ceftriaxone",
        "cefoxitin",
        "gentamicin",
        "amoxicillin",
        "clavulanate",
        "augmentin",
        "meropenem",
        "imipenem",
        "ertapenem",
        "clindamycin",
        "amikacin",
        "nitrofurantoin",
        "vancomycin",
        "erythromycin",
        "ampicillin",
        "penicillin",
        "oxacillin",
        "cloxacillin",
        "cefotaxime",
        "ceftazidime",
        "cefepime",
        "cefuroxime",
        "cephalexin",
        "piperacillin",
        "tazobactam",
        "azithromycin",
        "doxycycline",
        "tetracycline",
        "trimethoprim",
        "sulfamethoxazole",
        "cotrimoxazole",
        "chloramphenicol",
        "levofloxacin",
        "ofloxacin",
        "norfloxacin",
        "nalidixic",
        "acid",
        "colistin",
        "linezolid",
        "tigecycline",
        "fosfomycin",
        "metronidazole",
        "rifampicin",
        "aztreonam",
        "tobramycin",
        "streptomycin",
        "teicoplanin",
        "daptomycin",
        "mupirocin",
        "urine",
        "mkojo",
        "blood",
        "damu",
        "wound",
        "swab",
        "pus",
        "usaha",
        "kidonda",
        "sputum",
        "makohozi",
        "stool",
        "kinyesi",
        "csf",
        "cerebrospinal",
        "fluid",
        "throat",
        "nasal",
        "ear",
        "eye",
        "vaginal",
        "urethral",
        "cervical",
        "tissue",
        "ascitic",
        "pleural",
        "synovial",
        "catheter",
        "tip",
        "body",
        "culture",
        "microbiology",
        "antimicrobial",
        "susceptibility",
        "resistance",
        "resistant",
        "susceptible",
        "intermediate",
        "sensitive",
        "sensitivity",
        "laboratory",
        "lab",
        "maabara",
        "report",
        "ripoti",
        "form",
        "fomu",
        "slip",
        "slips",
        "record",
        "records",
        "isolate",
        "isolates",
        "weekly",
        "week",
        "starting",
        "submission",
        "containing",
        "summary",
        "table",
        "sheet",
        "page",
        "scan",
        "scanned",
        "photo",
        "picha",
        "simu",
        "kipimo",
        "ukinzani",
        "dawa",
        "matokeo",
        "majibu",
        "nakala",
        "iliyoskaniwa",
        "lliyoskaniwa",
        "data",
        "majaribio",
        "afyacity",
        "whonet",
        "amr",
        "ast",
        "inpatient",
        "outpatient",
        "male",
        "female",
        "adult",
        "child",
        "pediatric",
        "icu",
        "opd",
        "ipd",
        "positive",
        "growth",
        "pending",
        "verified",
        "approved",
        "submitted",
        "digital",
        "specimen",
        "organism",
        "pathogen",
        "bacteria",
        "bakteria",
        "vimelea",
        "antibiotic",
        "antibiotiki",
        "result",
        "date",
        "tarehe",
        "age",
        "group",
        "kundi",
        "umri",
        "sex",
        "gender",
        "jinsia",
        "setting",
        "hali",
        "mazingira",
        "namba",
        "faili",
        "sampuli",
        "aina",
        "jina",
        "real",
        "zero",
        "drug",
        "agent",
        "file",
    }
)
