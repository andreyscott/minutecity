/**
 * Jest global setup — polyfills and environment configuration.
 *
 * Runs after the test framework is installed but before each test file.
 */

// Polyfill AbortSignal.timeout for jsdom (available in Node 18+ but not in
// the jsdom browser environment that Jest uses).
if (typeof AbortSignal.timeout !== "function") {
  AbortSignal.timeout = (ms: number): AbortSignal => {
    const controller = new AbortController();
    setTimeout(() => controller.abort(new DOMException("TimeoutError", "TimeoutError")), ms);
    return controller.signal;
  };
}
