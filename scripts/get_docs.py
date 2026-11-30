"""Download the three Approved Documents (Crown copyright, Open Government Licence v3.0) into docs/."""
import urllib.request
from pathlib import Path

URLS = {
    "ADK.pdf": "https://assets.publishing.service.gov.uk/media/60d5bdcde90e07716f516cfd/Approved_Document_K.pdf",
    "ADM1.pdf": "https://assets.publishing.service.gov.uk/government/uploads/system/uploads/attachment_data/file/540330/BR_PDF_AD_M1_2015_with_2016_amendments_V3.pdf",
    "ADO.pdf": "https://assets.publishing.service.gov.uk/media/6218c5aad3bf7f4f0b29b624/ADO.pdf",
}
out = Path(__file__).resolve().parent.parent / "docs"
out.mkdir(exist_ok=True)
for name, url in URLS.items():
    print("downloading", name)
    urllib.request.urlretrieve(url, out / name)
