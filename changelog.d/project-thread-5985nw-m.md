### Fixed

- A role with no place no longer loses its dates. Work history writes its heading as `#### Role | | dates`, and one written `#### Role | dates` is read the same way, where the resume showed the employer's dates in place of the role's. Documents built that way before are blocked until **Check again** builds them anew.
- A workspace whose run notes name no model documents gives Claude your master resume and letter to start from. Before, it was told to start from documents it wasn't given.
