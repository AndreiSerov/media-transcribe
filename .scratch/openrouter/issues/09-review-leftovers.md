# 09: Review leftovers

**What to build:** Minor findings of the reviews, collected so that they don't hold up the tickets. None gives a wrong result on an answer seen so far.

**Blocked by:** 03, 04, 05, 06, 07

**Status:** ready-for-agent

From the review of 02 (all confirmed on made-up input):

- [ ] Take the spacing between words from the answer's own `text` when its characters match the words. Without it, an answer where no word starts with a space splits numbers and Latin pieces in Chinese text (`在 20 24 年`), and one stray leading space glues a whole answer together (`Hellotheremyfriend`).
- [ ] A closing mark returned as its own word (`」`, a second `！`) stays on the line it closes.
- [ ] Curly quotes and `…` get no spaces around them inside Chinese text.
- [ ] An empty MP3 no longer garbles the error message (the base64 removal replaces an empty string).
