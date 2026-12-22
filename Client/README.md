# Question upload client documentation

- [Service API and upload format](QUESTION_UPLOAD_SERVICE.md), including the
  worked-solution feedback field for all mixed-upload types
- [MHS design and upload format](MHS_QUESTION_SPEC.md)
- [LaTeX question-authoring guidelines](LATEX_AUTHORING_GUIDELINES.md)
- [Guided Practice authoring and upload API](GP_AUTHORING.md), with
  [example document](GP_EXAMPLE.json) and
  [JSON Schema](../static/schemas/gp-1.0.schema.json). The `/mx-create-gp` skill
  ([`.github/skills/mx-create-gp`](../.github/skills/mx-create-gp/SKILL.md)) generates and
  uploads GP drafts against this contract.

Keep the client specifications in this folder current whenever the upload
service's API, supported formats, limits, or processing behavior changes.
