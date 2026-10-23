# Vendored JavaScript

This directory holds one bundled file. It is generated, not hand-written. Do not edit it.

| File | Source | Licence | Version |
|---|---|---|---|
| `three-bundle.js` | three.js | MIT | 0.169.0 |

The bundle carries the three.js core, `GLTFLoader`, `OrbitControls`, and `RoomEnvironment`.
esbuild builds it as one IIFE that assigns `globalThis.EEDESIGNFOOTPRINTS3D`.

## Why an IIFE and not a module

**A gallery opens from `file://`, and a browser blocks both a module import and a `fetch`
from that origin.** An IIFE inlined into the page loads under that restriction. An ES module
does not, even inlined, as soon as it imports anything.

The same restriction decides how a GLB reaches the page. The gallery embeds each one as
base64 and hands the decoded bytes to `GLTFLoader.parse`, because `fetch` on a local file
is blocked.

## Licence

three.js is MIT licensed. The licence permits redistribution in source and binary form. This
is a vendored dependency, not code copied into this package, and it is not GPL. The rule
against importing the community footprint generator does not apply here.

## Rebuild

```
npm install three@0.169.0 esbuild@0.24.0
npx esbuild entry.js --bundle --minify --format=iife --target=es2020 --outfile=three-bundle.js
```

`entry.js`:

```js
import * as THREE from 'three';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import { RoomEnvironment } from 'three/examples/jsm/environments/RoomEnvironment.js';
globalThis.EEDESIGNFOOTPRINTS3D = { THREE, GLTFLoader, OrbitControls, RoomEnvironment };
```
