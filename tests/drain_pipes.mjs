// The browser checks spawn the mock server with a piped stderr. A pipe nobody reads fills up (about 200 KB of log), the server
// then blocks in its next log call and every later request hangs for ever (#519, #583). Read the output and drop it; a check
// that wants the log adds its own 'data' listener.
export function drainPipes(child) {
  child.stdout?.resume();
  child.stderr?.resume();
  return child;
}
