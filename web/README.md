# Website

What Tillkeeper is, what it catches, and a place to answer held payments. [How it works, and its settings](../docs/website.md).

```bash
npm ci
npm run dev     # Shows your changes at once, on http://localhost:3000
npm run check   # Style and types
npm run build   # The real website. The tests need it
npm run plain   # The same as plain files, without the pages that need a server. The tests need it too
npm test        # Set CHROMIUM_PATH if you do not have Chrome
```

`npm run dev` works without the service. The pages for owners need it: set `TILLKEEPER_URL`, or start everything with `make playground` in the main folder.

| Folder | What is in it |
|---|---|
| `app` | The pages |
| `components` | Parts that several pages use |
| `lib` | Reading results and docs, and talking to the service |
| `test` | Tests, most of them in a real browser, with a stand-in for the service |
