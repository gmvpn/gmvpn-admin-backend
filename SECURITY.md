# Security Policy

- Never commit secrets, tokens, database URLs, private keys, dumps, or production records.
- PostgreSQL must not be exposed to the public internet.
- Only the backend service may access the database.
- Runner credentials must be dedicated, revocable, and restricted to runner API operations.
- Never accept arbitrary shell commands, code, SQL, or unrestricted URLs from a runner request.
- Administrative write operations require authentication, explicit authorization, audit records, and confirmation.
- Keep production API behind HTTPS and a trusted reverse proxy.
- Report suspected vulnerabilities privately to the repository owner.
