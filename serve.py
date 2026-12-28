"""WebSocket entrypoint: serves harness.solve on $PORT using the serve protocol."""

import harness
import protocol

if __name__ == "__main__":
  protocol.run(harness.solve)
