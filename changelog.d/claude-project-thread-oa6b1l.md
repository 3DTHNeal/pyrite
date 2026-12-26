### Changed

- The fact check uses the assay at 1.10.0, copied from Drillcore. The new version adds a way to read figures in cents that Pyrite doesn't use, so no draft passes or fails differently. A draft that passed before is marked as passed by an older checker until it's checked again, which Pyrite does by itself for ready drafts.
