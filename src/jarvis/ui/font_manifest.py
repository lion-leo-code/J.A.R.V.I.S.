"""the bundled font files: where they come from and their checksums. no qt imports.

all three families are licensed under the sil open font license (ofl), which allows bundling
and redistribution as long as the licence text travels with the fonts (the OFL-*.txt files).
files are pinned to one commit of the google fonts repository and verified by sha-256.
"""

from __future__ import annotations

from dataclasses import dataclass

COMMIT = "1179807583d55291a13604e30b6affd988d08bb4"
BASE_URL = f"https://raw.githubusercontent.com/google/fonts/{COMMIT}/ofl"

EXPECTED_FAMILIES = ("Space Grotesk", "Inter", "IBM Plex Sans")


@dataclass(frozen=True)
class FontAsset:
    filename: str  # name inside src/jarvis/ui/assets/fonts
    remote_path: str  # path below BASE_URL (already url-encoded)
    sha256: str

    @property
    def url(self) -> str:
        return f"{BASE_URL}/{self.remote_path}"


ASSETS: tuple[FontAsset, ...] = (
    FontAsset(
        "SpaceGrotesk-Variable.ttf",
        "spacegrotesk/SpaceGrotesk%5Bwght%5D.ttf",
        "acad6de1fc93436f5c0f1f4137751ef04f1aea3063e7036535970ffcfbd79f72",
    ),
    FontAsset(
        "Inter-Variable.ttf",
        "inter/Inter%5Bopsz%2Cwght%5D.ttf",
        "29160a80ff49ddcab2c97711247e08b1fab27a484a329ce8b813d820dc559031",
    ),
    FontAsset(
        "IBMPlexSans-Variable.ttf",
        "ibmplexsans/IBMPlexSans%5Bwdth%2Cwght%5D.ttf",
        "3b031aa4216174205bd8471f88a49b91f093169e9e87bd5262242bc5967fe2e3",
    ),
    FontAsset(
        "OFL-SpaceGrotesk.txt",
        "spacegrotesk/OFL.txt",
        "564ce565c371c5e5bbf286006565a7c9aa55a9f56e7ca58d56e05d649dd61a72",
    ),
    FontAsset(
        "OFL-Inter.txt",
        "inter/OFL.txt",
        "5b9321a4298cfeb6b34354164a1c3afc3db114569984c502b9b35d988fd58c57",
    ),
    FontAsset(
        "OFL-IBMPlexSans.txt",
        "ibmplexsans/OFL.txt",
        "7e6b2818edbd8f6a01ae80641cc8f16a51080d08fb4e532be3a0b6f74adb07da",
    ),
)