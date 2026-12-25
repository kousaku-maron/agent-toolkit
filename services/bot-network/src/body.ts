/** Reads a body of at most `maxBytes`, or returns null. It counts the bytes as they arrive: Content-Length can be missing or wrong. */
export async function readCapped(body: ReadableStream<Uint8Array> | null, maxBytes: number): Promise<string | null> {
  const chunks: Uint8Array[] = [];
  let bytes = 0;
  for await (const chunk of body ?? []) {
    bytes += chunk.byteLength;
    if (bytes > maxBytes) return null;
    chunks.push(chunk);
  }
  return new Blob(chunks).text();
}
