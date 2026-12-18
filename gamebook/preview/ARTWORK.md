# Open-book preview assets

The preview only serves the files in [assets](./assets/) and the preview HTML. Each page samples its own paper from the blank book texture. The curl, botanical ornaments, diamonds and ink stroke are original SVGs. All lettering is live text.

- [Alegreya](./assets/Alegreya.ttf) and [Alegreya Italic](./assets/Alegreya-Italic.ttf) (reading page): [The Alegreya Project Authors](https://github.com/huertatipografica/Alegreya), [SIL OFL 1.1](./assets/Alegreya-LICENSE.txt).
- [EB Garamond](./assets/EBGaramond.ttf) and [EB Garamond Italic](./assets/EBGaramond-Italic.ttf): [EB Garamond Project Authors](https://github.com/octaviopardo/EBGaramond12), [SIL OFL 1.1](./assets/EBGaramond-LICENSE.txt).
- [Oooh Baby](./assets/OoohBaby.ttf): [Oooh Baby Project Authors](https://github.com/googlefonts/oooh-baby), [SIL OFL 1.1](./assets/OoohBaby-LICENSE.txt).
- [Inn interior](./assets/inn.webp): a scaled WebP of the project's existing generated opening illustration from [the local illustration archive](../../adventures/tooth_combat/illustrations/assets/S01_start/). No runtime access to any adventure directory is needed.

## Browser opening

- [Great Vibes](./assets/GreatVibes.ttf) by the [Great Vibes Pro Project Authors](https://github.com/googlefonts/great-vibes), [SIL OFL 1.1](./assets/GreatVibes-LICENSE.txt), is bundled for the gilt lettering. The title page uses EB Garamond Italic.
- [Blank binding](./assets/cover.webp) is a reusable WebP of an unlettered oxblood binding generated from the supplied reference with Imagegen. The bezel and tooling are part of the texture. The [portcullis](../../adventures/blackmoor/illustrations/emblem.png) is a separate transparent Imagegen engraving for that adventure only. The endpaper [rosette](./assets/rosette.svg) is original SVG geometry.
- The [inventory woodcuts](./assets/icons/woodcuts.png) and [quadrant styles](./assets/icons/woodcuts.css) are the supplied Phase 15C artwork. The live sheet uses its existing fonts and data, not the demonstration page.
- The [rules ribbon](./assets/ribbon.svg) is original SVG artwork. Its opaque green base, weave, gold stitching and folded edge sit beneath a live button label. [Ribbon placement](./assets/rules.css) follows the paper edge in the binding texture.
- Adjust the board timing and measured title fit in [opening.js](./assets/opening.js), the lettering areas and ruby glint in [opening.css](./assets/opening.css) and the shared paper animation in [turn.js](./assets/turn.js). The [outline instructions](../../prompts/outline.md) choose the subject; [cover.py](../cover.py) handles the image prompt, cache and author overrides.

## New artwork

These four original assets were generated with the built-in imagegen tool and packaged as WebP. The supplied reference is not included in the preview.

### [book.webp](./assets/book.webp)

Landscape 3:2, overhead product photograph for a realistic fantasy gamebook texture. One huge antique open BLANK ivory paper book fills the entire image corner to corner, on very dark espresso wood. Entire narrow worn russet-brown leather binding, rounded corners with subtle embossed gold tooling, barely visible beneath a stack of many thin uneven deckle-edged pages. Thin burgundy woven ribbon peeks out from foot of spine. Show only a tiny sliver of dark wood around the leather. Perfectly square-on orthographic top-down view, straight, symmetrical, equal pages, vertical narrow shaded gutter at exactly 50%. Warm soft light. Both pages completely blank and FLAT, unturned corners. Light buttery ivory reading surfaces, subtle fine paper grain and light age tan at edges, clean and pale in center. Photorealistic material detail. Absolutely NO marks, text, lines, numbers, images, folds, curls, hands or props on either page.

### [walnut.webp](./assets/walnut.webp)

Seamless material texture, top-down flat scan of an antique polished dark smoked walnut writing desk surface, very dark espresso brown with warm umber undertones. Fine irregular horizontal grain with elegant long rippling variations and scattered small scratches from wear, quiet, subdued, low contrast, almost black. Flat diffuse lighting, photorealistic, landscape 3:2. Edge to edge one continuous wood slab. No objects, no boards or planks, no reflections, no text, no borders.

### [village.webp](./assets/village.webp)

A beautiful wide panoramic horizontal 2:1 illustration, a highly detailed vintage black pen and ink wood engraving on pure white. A snowy mountain mining village at dusk. On the right foreground a welcoming timber and stone inn with white glowing mullioned windows and a swinging sign with a stag silhouette, icicles, snow on roof, stone chimney with curling white smoke. A white snow road with sled tracks curves from bottom center through the valley, passes a rough wooden fence on left, quaint miner cottages rising up snowy slopes and a very visible tall wooden mine headframe tower on the left, a high dramatic jagged snowy alpine peak rises above, sparse black fir trees. Snowflakes against charcoal sky. Victorian storybook quality, fine crosshatching, woodcut with exquisite intricate detail, rich dark ink balanced with abundant white highlights. The illustration itself has irregular feathered stippled edges fading to PURE WHITE on all four sides, especially corners, tight margins. No borders, no frame, no color, no typography, no text, NO paper texture, no book, just isolated print on white.

### [key.webp](./assets/key.webp)

A small exquisite Victorian engraving of a single antique brass skeleton key on completely pure white, square format, diagonal orientation from lower left (teeth) to upper right (handle). Intricate old-fashioned three-lobed open trefoil bow, long thin elegant stem, notched bit. A naturalistic pen-and-ink spot illustration for a vintage storybook, sharp fine black outlines and detailed crosshatching, subtle muted pale golden ochre watercolor on metal with white highlights. A few wisps of fine black hatched shadow just beneath the key. Entire object fully visible corner to corner, minimal margins. No other objects, text, letters, borders or paper texture.
