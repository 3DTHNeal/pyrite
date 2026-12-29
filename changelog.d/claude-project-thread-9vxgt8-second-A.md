### Added

- The assay warns, and never blocks, on more of what your record doesn't show:
  - a job you've left said as one you hold in any words, such as "I lead firmware at" or a summary's "currently leading";
  - citizenship, permanent residence, a green card, a visa, sponsorship, the right to work and a clearance, where no source says so;
  - "two decades of" anything your record's dates don't come to;
  - C++ or C# where your sources have only C, C where they have only C++, and tools such as Go, Access, React and Swift where they have only the ordinary word;
  - an answer that is only a degree, held to your master resume as a line under Education is.
- A "Yes" to an application question is worth a look unless your record has all the question names and it asks for no number, degree or job you have now. A yes to a licence your record gives, such as a driver's license, isn't. One you wrote yourself says so too, and stays as you wrote it.
- A ready draft that passed in an earlier month is checked again by itself before it counts as passed, as after an update, with no Claude call.

### Changed

- A generic resume that passed lists what's worth a look under it, and `pyrite generic --list` and `pyrite refresh` print it.

### Fixed

- A rough share such as "about half" or "a third" passed when any two numbers on one line of your sources came to it, two dates included. It's now asked about unless a line gives it for the same thing, and so are "most of" and "nearly all of" with a result, as in "most of my students passed".
- Questions you'd all answered yourself were still shown as not drafted yet.
