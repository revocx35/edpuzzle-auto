# Bundled extension

`edpuzzle_ai.xpi` is the Firefox add-on **Edpuzzle AI 1.1.0** from
[revocx35/edpuzzle_ai](https://github.com/revocx35/edpuzzle_ai), tag `v1.1.0`,
attached to that repository's release. It is installed into the kiosk profile so the
container behaves exactly like the extension-managed product: question detection, answer
highlighting, auto mode (select → submit → continue → finish).

- File: `ext/edpuzzle_ai.xpi`
- Version: 1.1.0
- sha256: `8b2e17cc0f823266a101bcc3b94427d8133ce2d4ef4a530c5bdc68894d0c6378`
- Built with `npm run build` from that repo (runtime files only).

This app also **vendors two of that extension's source files** into `app/jsvendor/` and uses
them directly in the page (`shared.js`, `scrape.js`). Keep both copies in step:

```bash
# update the vendored copy from a newer extension release
git clone https://github.com/revocx35/edpuzzle_ai /tmp/edpuzzle_ai
cp /tmp/edpuzzle_ai/src/shared.js app/jsvendor/shared.js
cp /tmp/edpuzzle_ai/src/scrape.js app/jsvendor/scrape.js
cp /tmp/edpuzzle_ai/dist/edpuzzle_ai-<version>.zip ext/edpuzzle_ai.xpi
sha256sum ext/edpuzzle_ai.xpi app/jsvendor/*.js   # update this file + Dockerfile EXTENSION_VERSION
```

`bridge.js` is written for this app and is not part of the extension.
