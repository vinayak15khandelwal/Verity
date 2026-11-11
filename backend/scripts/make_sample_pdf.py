"""Generates sample_docs/trailhead-2p-tent-manual.pdf (a multi-page PDF so page citations can be shown)."""
import pathlib
import pymupdf

PAGES = [
    ("Trailhead 2P Tent - Owner's Manual", "Product overview",
     "The Trailhead 2P is a freestanding two-person, three-season tent. Packed weight is 4.2 pounds (1.9 kg). "
     "The floor area is 29 square feet and the peak height is 40 inches. The tent ships with a rainfly, two poles, "
     "eight stakes, a footprint, and a stuff sack. The tent body is breathable ripstop nylon and the rainfly is "
     "coated polyester rated to 1,500 millimeters of waterproofing."),
    ("Setting up the tent", "Assembly steps",
     "Lay the footprint flat and place the tent body on top. Join the two pole sections and thread them through "
     "the sleeves in an X shape. Insert the pole ends into the grommets at each corner. Clip the body to the poles "
     "and drape the rainfly over the top. Secure all eight stakes at a 45 degree angle, then tension the guy lines. "
     "Setup takes about 8 minutes for two people. Never use the tent in winds above 35 miles per hour."),
    ("Care and storage", "Keeping your tent in good condition",
     "Always dry the tent completely before storing it. Storing a damp tent causes mildew, which is not covered by "
     "the warranty. Clean with lukewarm water and a soft sponge; never use detergent, bleach, or a washing machine. "
     "Store the tent loosely in a cool, dry place, not tightly compressed in the stuff sack. Do not apply heat "
     "from a stove or heater near the fabric. The tent is not designed for use with a wood stove."),
]

def main() -> None:
    out = pathlib.Path(__file__).resolve().parents[2] / "sample_docs" / "trailhead-2p-tent-manual.pdf"
    doc = pymupdf.open()
    for title, sub, body in PAGES:
        page = doc.new_page()
        page.insert_text((60, 80), title, fontsize=20)
        page.insert_text((60, 112), sub, fontsize=13)
        page.insert_textbox(pymupdf.Rect(60, 140, 540, 720), body, fontsize=12, lineheight=1.4)
    doc.save(out)
    print("wrote", out)

if __name__ == "__main__":
    main()
