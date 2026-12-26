### Changed

- On Windows, Pyrite's alerts no longer pile up on the screen. A new alert takes in the ones you haven't closed, such as "Pyrite: 3 alerts", and **Close all** closes them together.

### Fixed

- On a busy Windows computer, opening or stopping Pyrite could say that its own dashboard "wasn't started in a way Pyrite can stop". It now waits longer for Windows to say what the program is.
- On Windows, a confirmation code's notification goes away once the code is used, cancelled, replaced or expired. It used to stay until you closed it, still saying to type the code.
- Running Pyrite's own tests no longer shows real notifications. A full run used to send 39, each saying that something had failed.
