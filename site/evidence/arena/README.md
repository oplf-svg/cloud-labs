# Rounds of the arena

Each file here is one real round, as the arena's public address gives it out (`/rounds/<name>`). The site's page counts all
of them, and plays the newest of each attack that began. A round that never began (the arena was not ready, or a part died
first) is counted and listed, and cannot be played. **Every round that was played up to the newest one is here,** also one that the attack won or that nobody
could judge. The judge's own file is in a bucket where no round can be written over. It holds the same, and also the fingerprints of the messages.

New rounds come with `node scripts/fetch-arena.mjs <the arena's address>`, run in `site`. It saves every round that is not
here yet, byte for byte, and saves nothing if one is not in its form or if the files would not add up to the arena's own
counts. The arena lists only its newest 30, so fetch before more than 30 have been played since the last time.

The made-up rounds that the tests use are in [site/pages/fixtures/arena](../../pages/fixtures/arena). They name an image of forty
zeros, and the build stops if one of them lands here.
