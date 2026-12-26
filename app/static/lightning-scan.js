"use strict";
const t = (message) => window.oakgateTranslate ? window.oakgateTranslate(message) : message;


import QrScanner from "/static/qr-scanner.min.js";

const root = document.querySelector("[data-lightning-scanner]");
const video = root?.querySelector("[data-scanner-video]");
const status = root?.querySelector("[data-scanner-status]");
const startButton = root?.querySelector("[data-scanner-start]");
const stopButton = root?.querySelector("[data-scanner-stop]");
const resultInput = document.querySelector("[data-scanner-result]");
const scanForm = document.querySelector("[data-scanner-form]");
const symbologyInput = document.querySelector("[data-scanner-symbology]");
const payloadInput = document.querySelector("[data-scanner-payload]");

if (
  root instanceof HTMLElement &&
  video instanceof HTMLVideoElement &&
  status instanceof HTMLElement &&
  startButton instanceof HTMLButtonElement &&
  stopButton instanceof HTMLButtonElement &&
  resultInput instanceof HTMLInputElement &&
  scanForm instanceof HTMLFormElement
) {
  let accepted = false;
  let cameraRunning = false;
  let paused = false;
  const pasteButton = document.querySelector("[data-scanner-paste]");
  const pasteStatus = document.querySelector("[data-paste-status]");
  let detector = null;
  let detecting = false;
  const cameraAvailable =
    window.isSecureContext &&
    navigator.mediaDevices != null &&
    typeof navigator.mediaDevices.getUserMedia === "function";

  const acceptResult = (result) => {
      if (accepted || paused) return;
      accepted = true;
      // Do not trim the payload: ASCII GS (0x1D) defines GS1 field boundaries.
      const scannedValue = String(result.data || "");
      if (!scannedValue) {
        accepted = false;
        status.textContent = t("The QR code did not contain any data. Try again.");
        return;
      }
      resultInput.value = scannedValue;
      // Preserve the SDK string even if an HTML text input normalizes line breaks.
      if (payloadInput) {
        const bytes = new TextEncoder().encode(scannedValue);
        let binary = "";
        for (const byte of bytes) binary += String.fromCharCode(byte);
        payloadInput.value = btoa(binary);
      }
      if (symbologyInput) symbologyInput.value = result.symbology || "qr_code";
      status.textContent = t("Code acquired. Checking the next step\u2026");
      scanner.stop();
      cameraRunning = false;
      startButton.hidden = false;
      startButton.disabled = false;
      stopButton.hidden = true;
      scanForm.requestSubmit();
    };
  const scanner = new QrScanner(
    video,
    acceptResult,
    {
      preferredCamera: "environment",
      highlightScanRegion: true,
      highlightCodeOutline: true,
      maxScansPerSecond: 10,
      calculateScanRegion: (video) => {
        // Keep the familiar aiming region, but retain more detail in dense codes.
        const size = Math.round(2 / 3 * Math.min(video.videoWidth, video.videoHeight));
        const resolution = Math.min(800, size);
        return {
          x: Math.round((video.videoWidth - size) / 2),
          y: Math.round((video.videoHeight - size) / 2),
          width: size, height: size,
          downScaledWidth: resolution, downScaledHeight: resolution,
        };
      },
      returnDetailedScanResult: true,
      onDecodeError: (error) => {
        if (accepted || !cameraRunning) return;
        const message = String(error?.message || error || "");
        if (message && message !== QrScanner.NO_QR_CODE_FOUND) {
          console.warn("QR decoder error", error);
          status.textContent =
            t("No code acquired yet. Hold one supported barcode clearly in view, or paste its text below.");
        }
      },
    },
  );

  resultInput.addEventListener("input", () => {
    if (pasteStatus) pasteStatus.hidden = true;
    if (symbologyInput) symbologyInput.value = "";
    if (payloadInput) payloadInput.value = "";
  });
  // QrScanner remains the cross-browser QR fallback. Native decoding adds
  // other symbologies where available, without inventing a GS1/FNC1 flag.
  if ("BarcodeDetector" in window) {
    BarcodeDetector.getSupportedFormats().then((formats) => {
      const supported = formats.filter((f) => ["data_matrix", "code_128", "ean_8", "ean_13", "upc_a", "upc_e"].includes(f));
      if (supported.length) detector = new BarcodeDetector({ formats: supported });
    }).catch(() => {});
  }
  const barcodeTimer = window.setInterval(async () => {
    if (!detector || !cameraRunning || accepted || detecting || video.readyState < 2) return;
    detecting = true;
    try {
      const results = await detector.detect(video);
      if (results.length === 1 && cameraRunning && !accepted) {
        acceptResult({ data: results[0].rawValue, symbology: results[0].format });
      } else if (results.length > 1) {
        status.textContent = t("Multiple barcodes detected. Show one barcode at a time.");
      }
    } catch (_error) {
      // QR acquisition and manual input remain available.
    } finally {
      detecting = false;
    }
  }, 400);

  const stop = () => {
    paused = true;
    cameraRunning = false;
    scanner.stop();
    startButton.hidden = false;
    startButton.disabled = false;
    stopButton.hidden = true;
    if (!accepted) status.textContent = t("Camera scanning stopped.");
  };

  const start = async () => {
    if (!cameraAvailable) {
      video.hidden = true;
      startButton.hidden = true;
      stopButton.hidden = true;
      status.textContent =
        t("Camera scanning requires HTTPS when Safebox is opened from another device. Enter the code manually below.");
      return;
    }
    accepted = false;
    paused = false;
    startButton.disabled = true;
    status.textContent = t("Requesting camera access\u2026");
    try {
      await scanner.start();
      if (paused) {
        scanner.stop();
        return;
      }
      cameraRunning = true;
      startButton.hidden = true;
      startButton.disabled = false;
      stopButton.hidden = false;
      status.textContent = t("Camera active. Hold one supported barcode in view.");
    } catch (_error) {
      startButton.hidden = false;
      startButton.disabled = false;
      status.textContent =
        t("Camera access was unavailable. Check browser permission or enter the address manually.");
    }
  };

  if (pasteButton && pasteStatus) {
    pasteButton.hidden = false;
    pasteButton.addEventListener("click", async () => {
      if (accepted || pasteButton.disabled) return;
      stop();
      startButton.hidden = !cameraAvailable;
      pasteButton.disabled = true;
      startButton.disabled = true;
      try {
        const text = await navigator.clipboard.readText();
        if (!text || !text.trim()) throw new Error("Empty clipboard");
        resultInput.value = text;
        // Clear any prior camera payload and barcode format.
        resultInput.dispatchEvent(new Event("input", { bubbles: true }));
        pasteStatus.textContent = pasteButton.dataset.ready;
      } catch (_) {
        pasteStatus.textContent = pasteButton.dataset.failed;
        resultInput.focus();
      } finally {
        pasteStatus.hidden = false;
        pasteButton.disabled = false;
        startButton.disabled = false;
      }
    });
  }

  // Android returns a public Clear request through the verified wallet port.
  // Submit only to the same review form as the camera. No payment action here.
  const bluetooth = document.querySelector("[data-scanner-bluetooth]");
  if (bluetooth && window.connectWalletNfc) {
    let port, pending, timer;
    const reset = (message) => {
      clearTimeout(timer);
      pending = null;
      bluetooth.disabled = false;
      startButton.disabled = false;
      if (pasteButton) pasteButton.disabled = false;
      if (message) status.textContent = message;
    };
    const cancel = () => {
      if (pending) {
        try { port?.postMessage("cancel:" + pending); } catch {}
        reset(bluetooth.dataset.retry);
      }
    };
    window.connectWalletNfc(channel => {
      port = channel;
      port.postMessage("pos_probe");
    }, event => {
      if (event.data === "oakgate-pos-scan-v1") bluetooth.hidden = false;
      if (!pending || typeof event.data !== "string" || !event.data.startsWith(pending + ":")) return;
      const result = event.data.slice(pending.length + 1);
      reset(bluetooth.dataset.retry);
      if (!/^request:creqA[A-Za-z0-9_-]{360}$/.test(result)) return;
      paused = false;
      acceptResult({data: result.slice(8), symbology: "bluetooth"});
    }, {
      busy: () => Boolean(pending),
      disconnected() { cancel(); port = null; bluetooth.hidden = true; }
    });
    bluetooth.addEventListener("click", () => {
      if (!port || pending || accepted || bluetooth.hidden || pasteButton?.disabled) return;
      stop();
      startButton.hidden = !cameraAvailable;
      startButton.disabled = bluetooth.disabled = true;
      if (pasteButton) pasteButton.disabled = true;
      status.textContent = bluetooth.dataset.wait;
      try {
        pending = crypto.randomUUID();
        timer = setTimeout(cancel, 155000);
        port.postMessage("pos_scan:" + pending);
        location.href = "intent://payment-request/" + pending +
          "#Intent;scheme=oakgatereader;package=dev.safebox.oakgate.pilot.live;end";
      } catch { cancel(); reset(bluetooth.dataset.retry); }
    });
    resultInput.addEventListener("input", cancel);
    scanForm.addEventListener("submit", cancel);
    window.addEventListener("pagehide", () => { cancel(); port = null; bluetooth.hidden = true; });
  }

  startButton.addEventListener("click", start);
  stopButton.addEventListener("click", stop);
  window.addEventListener("pagehide", () => {
    cameraRunning = false;
    window.clearInterval(barcodeTimer);
    scanner.destroy();
  }, { once: true });
  if (cameraAvailable) {
    void start();
  } else {
    video.hidden = true;
    startButton.hidden = true;
    status.textContent =
      t("Camera scanning requires HTTPS when Safebox is opened from another device. Enter the code manually below.");
  }
}
