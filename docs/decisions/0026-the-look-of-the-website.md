# 0026: The website is cream, black and orange

Date: 24 December 2026

## The question

The first website worked, but it looked dry: dark everywhere, with one long column of text. The owner looked at ten designs and picked one. How do we use it on every page, without making the pages harder to read or less honest?

## What we decided

1. **Three colours.** Cream is the page, black is the stage at the top of it, and orange is for what matters: the main button, the tab you are on, and a blocked payment.
2. **The three answers look the same everywhere.** Allow is white, hold is black, block is orange. Each one also has its word and a sign, so nobody has to tell colours apart.
3. **The first page shows, it does not explain.** Three payments with their answers, and one chart with four views. Two of the four show what Tillkeeper misses and what it costs. Long texts and code are in the docs.
4. **Words on orange are large or black.** White on this orange has a contrast of 3 to 1. [That is enough for large or bold text only](https://www.w3.org/WAI/WCAG22/Understanding/contrast-minimum.html). So small words on it are black. A test looks at the contrast on every kind of page.
5. **The home page shows numbers only from the results.** A page that has no result to show does not build.
6. **We looked for the mistakes that many websites share,** and changed what we found:
   - A small label right above the headline and a box of frosted glass are on [a list of 16 patterns that make many new websites look the same](https://www.adriankrebs.ch/blog/design-slop/). The label is now below the cards, where it also says that the shops are made up. The chart stands on plain white.
   - Nothing on a page is smaller than 12 pixels. On a phone, menus and buttons are about 44 pixels high, [enough for a finger](https://www.w3.org/WAI/WCAG22/Understanding/target-size-enhanced.html).
   - Quotation marks are the ones of a printed text, large amounts have commas, and a date or a shop's address does not break in the middle of a word. These are from [a public list of good habits](https://vercel.com/design/guidelines).
   - The words in the film stay for 0.4 seconds a word. [The BBC gives subtitles 0.33 to 0.375](https://www.bbc.co.uk/accessibility/forproducts/guides/subtitles/). A pointer shows where we click.
7. **A phone gets the same page, drawn smaller.** At first, a phone showed the letters and spaces of a laptop, and only one of the three cards. Now all sizes shrink together, and all three answers fit on the first screen of an iPhone 12 Pro, where the browser leaves 390 by 664 pixels. Text to read is 16 pixels. Charts keep their names on the left, and the two sides of a comparison stay next to each other. The film is small and opens on the whole screen.

## What else we looked at

- **Green, amber and red for the answers.** Many people know them from traffic lights. But with orange as the main colour, amber would look like a button.
- **A light and a dark version.** Twice the work for each change, and the picture works with one of them only.
- **The other nine designs.** One of them, with layers, was almost picked. On a phone it needs a lot of scrolling before it says something.

## What it costs us

- The picture and the two typefaces are together about 97 KB to load.
- Seven names do not fit under the small chart if it is narrow, so they stand inside the bars there.
