// 32 ms mono blocks. Never route microphone audio to the speakers.
class Frames extends AudioWorkletProcessor {
  frame = new Float32Array(512);
  index = 0;
  process(inputs) {
    const channel = inputs[0]?.[0];
    if (channel)
      for (const sample of channel) {
        this.frame[this.index++] = sample;
        if (this.index === this.frame.length) {
          this.port.postMessage(this.frame, [this.frame.buffer]);
          this.frame = new Float32Array(512);
          this.index = 0;
        }
      }
    return true;
  }
}
registerProcessor("slotpilot-frames", Frames);
