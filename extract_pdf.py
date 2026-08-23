import os
import pymupdf  # PyMuPDF

dir_path = r"d:\ParkEase AI\ParkEase AI Requuirments"
out_path = r"d:\ParkEase AI\extracted_texts.txt"

with open(out_path, "w", encoding="utf-8") as out_f:
    for filename in os.listdir(dir_path):
        if filename.endswith(".pdf"):
            pdf_path = os.path.join(dir_path, filename)
            out_f.write(f"=== File: {filename} ===\n")
            try:
                doc = pymupdf.open(pdf_path)
                # Extract text from the first 2 pages
                for page_num in range(min(2, len(doc))):
                    page = doc.load_page(page_num)
                    out_f.write(page.get_text("text"))
                out_f.write("\n\n")
            except Exception as e:
                out_f.write(f"Error reading {filename}: {e}\n\n")

print("Extraction complete.")
