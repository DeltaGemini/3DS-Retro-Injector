# Third-party material

3DS Retro Injector is a web front end. The conversion is done by **gba2cia** and **vcinject**, which the Docker
build compiles or installs from pinned upstream commits (`GBA2CIA_REF` and `VCINJECT_REF` in the `Dockerfile`).
The 3D banners and the emulators for non-GBA consoles are not included: they come from files you add
on the Templates page.

| Component | Origin | Licence |
|-----------|--------|---------|
| gba2cia (Copyright (c) 2026 Loic Aviez) | [lxwiq/gba-to-3ds-cia](https://github.com/lxwiq/gba-to-3ds-cia) | MIT |
| Structural template bytes inside gba2cia | [vedoot/vcoven](https://github.com/vedoot/vcoven) | MIT |
| GBA player built into gba2cia (dual-screen mode), built with the mGBA core | [mGBA](https://github.com/mgba-emu/mgba) | MPL-2.0 |
| vcinject (Copyright (c) 2026 Yanik Fuchs), the Virtual Console look and the other consoles | [petter1/vcinject](https://github.com/petter1/vcinject), built from the fork [DeltaGemini/vcinject](https://github.com/DeltaGemini/vcinject) (libretro thumbnails fix) | MIT |
| The banner language-tag fix (finding; this project's code is an independent Python implementation) | [pivotiiii/nsui_banner_fixer](https://github.com/pivotiiii/nsui_banner_fixer) | MIT |
| The GBA VC settings block layout, incl. the lid-close buttons field (documentation; this project's code is independent) | [joemck/agb_edit](https://github.com/joemck/agb_edit) | MIT |
| makerom | [3DSGuy/Project_CTR](https://github.com/3DSGuy/Project_CTR) | MIT |
| bannertool | [carstene1ns/3ds-bannertool](https://github.com/carstene1ns/3ds-bannertool) | MIT |
| Banner template inside gba2cia | bannertool forks (Steveice10, carstene1ns, diasurgical) | MIT |

The image carries upstream's own `LICENSE` and `NOTICE.md` in `/usr/share/licenses/gba2cia/`.
The mGBA source is available from its repository above.

Game Boy and Game Boy Color games run inside **Goomba Color** (Flubba and Dwedit; the
[lesserkuma fork](https://github.com/lesserkuma/goombacolor) is used). It is downloaded at run time and is
not part of this repository or the image. Its source repositories state no licence.

No game data is included. Use dumps of games you own.
