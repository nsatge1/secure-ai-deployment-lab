# Step 5b: ingestion with chunking, local embeddings and least-privilege writes

## Why are symbolic links refused during ingestion?

Symbolic links are refused because a link could make the ingestion read documents that are not authorized for ingestion. A symbolic link redirects the ingestion to the file it points to, for example a secret file. The ingestion would then store the database password, and someone could ask the chatbot for it. This is the OWASP LLM02 risk.

## Why are the embeddings calculated before the database transaction?

The embeddings are calculated before the transaction because this operation is slow. If we ran it during the transaction, the database would be blocked by this transaction for the whole embedding operation, which is not necessary.

## What happens if Ollama crashes during ingestion?

If Ollama crashes during ingestion, the ingestion stops, nothing changes in the database, and `make ingest` returns a network error with a non-zero exit code (0 means success). Once Ollama has restarted or is reachable again, we can run `make ingest` again, and the script resumes where it stopped.

## Why is the "no documents found" safety net important?

The safety net is important because if the script continued, the whole database would be deleted. So if no document is found, the script stops.

## Why do we use `%s` as query parameters?

We use `%s` as query parameters because the driver sends the query and the document text separately. If the document text is poisoned with an SQL injection, the text is not treated as part of the SQL query. Unlike SQL, prompt injection is much harder to protect against. SQL separates code from data, but an LLM has a single channel: the developer's instructions and the document text arrive together in the same prompt, in natural language. There is no equivalent of `%s` for an LLM, so it is difficult to tell an injection apart from legitimate text. We cannot fully prevent it; we can only mitigate it (step 6). This is why prompt injection is ranked first in the OWASP Top 10 for LLM Applications (LLM01).

## Why do we use `SecretStr`?

Because if the password is logged, it is displayed as `*****`.
