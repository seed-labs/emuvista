# KnowledgeBundle

A company knowledge base using BookStack, MariaDB and native signed SAML login. Employee
IDs map to external authentication IDs; the directory adapter updates accounts
through the native API. Employees are editors; Company admin maps to the native administrator.

Use the common configuration/network methods and `connectIdentity()`. The bundle
uses `solidnerd/bookstack:26.9.3` directly and configures port 80 during compilation.
No separate knowledge image build is required.
`setSavePath()` preserves the database, uploads and application keys.
See [H98](../../../examples/H98_virtual_company/) for company login and deployment.
