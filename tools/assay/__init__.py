"""The assay: deterministic checks that a piece of generated text claims nothing its sources don't support.

It knows nothing about any one use of it. Every function here takes text and the evidence to judge it by, and
returns what it found. It reads no files of its own choosing, starts no programs, opens no network connection and calls
no model, so the same input always gets the same verdict and there is nothing in it to persuade. A test holds it to
that: nothing here may import from outside this package except a short list of standard-library modules.

- `text`: reading text as a reader sees it, so look-alike letters, invisible characters and emphasis can't hide a word.
- `factbank`: the sections of a hand-written fact bank, and which parts of it approve nothing.
- `numbers`: numbers keep their value and scale, and multiples, fractions and spelled-out numbers count as numbers.
  A policy says how closely the evidence must state a figure: exactly, or as a filing's table does.
- `findings`: what a check found as data, with its place in the text, for a caller that stores or shows results.
- `terms`: specialist terms the sources never use, and terms borrowed from a reference text that isn't evidence.
- `names`: confidential names, blocked however they're split, joined, pluralized or respelled with digits.
- `titles`: titles and credentials put together from real words, which no title of the evidence gives whole.
- `claims`: unsupported claims, however their percentages are written, and when a sentence names one only to deny it.
- `links`: web addresses, domains and emails the sources don't write.
- `binding`: each figure held to the facts a passage cites, read by their ids, rather than to any fact anywhere.
- `seal`: hashes that tie a verdict to the exact text, sources and rules it judged, and to this version of the checker.

A tool builds its own gate from these, adding the rules particular to what it writes.
"""

# The checker's own version, apart from any tool's built on it. The minor number goes up whenever a verdict could change
# under some policy, and the major one when a caller would have to change too, so a seal that records it says which rules
# gave a pass. 1.0 was the package with findings and policies, and 1.1 adds what a policy sets aside as not measured.
# 1.2 sets aside a day with no year, a reference to a place in a document and two more kinds of identifier, and lets a
# policy read scale widely: after a currency code, in the plural, and once for a range. 1.3 leaves out HTML comments,
# which print nothing, so a word or number split by one is read whole. 1.4 adds `titles`, blocks a confidential name
# respelled with digits (Blueb1rd), and no longer lets a bare number support one written with a scale letter after a
# space: "212 tests" doesn't approve "212 K". 1.5 reads a multiple in words with a number in it as that multiple in
# digits ("tenfold" is 10x), no longer reads a count of figures ("the seven figures accepted") as the idiom for a sum,
# adds `numbers.rounds`, the figure a rounded one comes from, and reads R&D as one word and "Executive MBA" as no title.
# 1.6 lets a policy read thousands grouped by spaces, 58 000, as one number. 1.7 adds `binding`, each figure held to the
# facts a passage cites, and reads a fact's id, {#id} at the end of its line, as naming it and stating nothing. 1.8 sets
# aside a hash, such as a commit's 314e623, as no figure, and reads a dotted name in a code span, `Flask.run`, as code
# unless it ends as the commonest sites do. 1.9 reads "half of" as a claim, as "half the" was, and the two as one: "half
# the URLs" is supported by evidence giving half of them. 1.10 lets a policy read a figure in cents as that amount in
# whole units, and the measured policy does: 62 cents is $0.62, and evidence giving 30 cents supports $0.30. A figure in
# cents is matched at that scale only, and never as one written in whole units: 62 cents is no $62 and no $620,000, nor
# 620 of anything. A bare 62 may be in cents by a unit stated elsewhere, so it and 62 cents hold each other. It adds
# `numbers.readings`, each way evidence may hold a figure, and `numbers.evidence_in`, evidence from quantities read. 1.11
# reads a figure by what it says where it was read by its digits alone, or not at all: x8, 8-times, twentyfold, 7-figure,
# 2/3 and ⅔, $3.000.000, 7_000, USD900K and 4O. Evidence holds one that it gives in any form, and works none out. One dot
# before three digits, 7.000, is read both ways. "35-percent" is a percentage, and the ones of "weekly 1:1s" are no
# figures. It adds `claims.mentions`, which finds a pattern with a percentage however the text or the pattern writes it.
__version__ = "1.11.0"
