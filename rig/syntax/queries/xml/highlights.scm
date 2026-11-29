; Highlighting for XML, written for Rig.
; Capture names are the editor's fixed vocabulary; each is also a face name.
; A later pattern wins over an earlier one for the same text.

(Comment) @comment

(AttValue) @string
(CDSect) @string
[(EntityRef) (CharRef) (PEReference)] @constant

(STag (Name) @keyword)
(ETag (Name) @keyword)
(EmptyElemTag (Name) @keyword)
(Attribute (Name) @type)

(XMLDecl) @decorator
(PI) @decorator
(doctypedecl) @decorator
(XMLDecl [(VersionNum) (EncName)] @string)
