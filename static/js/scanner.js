const scanner = document.querySelector("[data-scanner]");

if (scanner) {
  const video = scanner.querySelector("[data-camera-video]");
  const cameraMessage = scanner.querySelector("[data-camera-message]");
  const cameraIndicator = scanner.querySelector("[data-camera-indicator]");
  const captureButton = scanner.querySelector("[data-capture]");
  const facingButtons = [...scanner.querySelectorAll("[data-facing]")];
  const cameraSelectWrap = scanner.querySelector("[data-camera-select-wrap]");
  const cameraSelect = scanner.querySelector("[data-camera-select]");
  const pageCount = scanner.querySelector("[data-page-count]");
  const pageEmpty = scanner.querySelector("[data-page-empty]");
  const thumbnails = scanner.querySelector("[data-page-thumbnails]");
  const pageEditor = scanner.querySelector("[data-page-editor]");
  const preview = scanner.querySelector("[data-page-preview]");
  const selectedPageLabel = scanner.querySelector("[data-selected-page-label]");
  const cropStage = scanner.querySelector("[data-crop-stage]");
  const cropSelection = scanner.querySelector("[data-crop-selection]");
  const cropInstruction = scanner.querySelector("[data-crop-instruction]");
  const cropActions = scanner.querySelector("[data-crop-actions]");
  const saveForm = scanner.querySelector("[data-save-form]");
  const saveButton = scanner.querySelector("[data-save-button]");
  const saveStatus = scanner.querySelector("[data-save-status]");
  const maxPages = 30;
  const maxBytes = 15 * 1024 * 1024;
  const isMobile = Boolean(
    navigator.userAgentData?.mobile ||
      /Android|iPhone|iPad|iPod|Mobile/i.test(navigator.userAgent) ||
      (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1),
  );

  let stream = null;
  let facingMode = isMobile ? "environment" : "user";
  let selectedDeviceId = "";
  let pages = [];
  let selectedIndex = -1;
  let retakeIndex = -1;
  let cameraRequestId = 0;
  let cropMode = false;
  let cropStart = null;
  let cropRect = null;
  let previewUrl = "";

  const setCameraMessage = (message, isError = false) => {
    cameraMessage.textContent = message;
    cameraIndicator.classList.toggle("is-error", isError);
    cameraIndicator.classList.toggle("is-live", !isError && Boolean(stream));
  };

  const setFacingMode = (mode) => {
    facingMode = mode;
    selectedDeviceId = "";
    cameraSelect.value = "";
    facingButtons.forEach((button) => {
      const active = button.dataset.facing === mode;
      button.classList.toggle("is-active", active);
      button.setAttribute("aria-pressed", String(active));
    });
    startCamera();
  };

  const refreshCameraChoices = async () => {
    if (!navigator.mediaDevices.enumerateDevices) return;
    try {
      const devices = await navigator.mediaDevices.enumerateDevices();
      const cameras = devices.filter((device) => device.kind === "videoinput");
      cameraSelect.replaceChildren(new Option("Choose a camera", ""));
      cameras.forEach((camera, index) => {
        cameraSelect.add(new Option(camera.label || `Camera ${index + 1}`, camera.deviceId));
      });
      cameraSelect.value = selectedDeviceId;
      cameraSelectWrap.hidden = cameras.length < 2;
    } catch (error) {
      console.error("Could not list available cameras.", error);
    }
  };

  async function startCamera() {
    const requestId = ++cameraRequestId;
    if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia) {
      stream = null;
      captureButton.disabled = true;
      cameraIndicator.classList.remove("is-live");
      setCameraMessage(
        "Camera access requires a secure connection. Open DocuVision over HTTPS, or use localhost during development.",
        true,
      );
      return;
    }

    if (stream) {
      stream.getTracks().forEach((track) => track.stop());
      stream = null;
    }
    captureButton.disabled = true;
    cameraIndicator.classList.remove("is-live");
    setCameraMessage("Connecting to camera…");

    const videoConstraints = {
      width: { ideal: 1920 },
      height: { ideal: 1080 },
    };
    if (selectedDeviceId) videoConstraints.deviceId = { exact: selectedDeviceId };
    else videoConstraints.facingMode = { ideal: facingMode };

    try {
      const newStream = await navigator.mediaDevices.getUserMedia({ audio: false, video: videoConstraints });
      if (requestId !== cameraRequestId) {
        newStream.getTracks().forEach((track) => track.stop());
        return;
      }
      stream = newStream;
      video.srcObject = newStream;
      await video.play();
      cameraMessage.textContent = "";
      cameraIndicator.classList.remove("is-error");
      cameraIndicator.classList.add("is-live");
      captureButton.disabled = false;
      await refreshCameraChoices();
      newStream.getVideoTracks()[0]?.addEventListener("ended", () => {
        if (stream !== newStream) return;
        captureButton.disabled = true;
        stream = null;
        setCameraMessage("The camera connection ended. Restart the camera to continue.", true);
      });
    } catch (error) {
      if (requestId !== cameraRequestId) return;
      stream = null;
      captureButton.disabled = true;
      cameraIndicator.classList.remove("is-live");
      const message =
        error.name === "NotAllowedError"
          ? "Camera permission was denied. Allow camera access in your browser settings, then restart the camera."
          : error.name === "NotFoundError"
            ? "No camera was found. Connect a webcam or use a device with a camera."
            : error.name === "NotReadableError"
              ? "The camera is already in use by another app. Close it and restart the camera."
              : "The camera could not be started. Check browser permissions and try again.";
      setCameraMessage(message, true);
    }
  }

  const pageUrl = (page) => {
    if (!page.url) page.url = URL.createObjectURL(page.blob);
    return page.url;
  };

  const setPageBlob = (index, blob) => {
    if (pages[index].url) URL.revokeObjectURL(pages[index].url);
    pages[index] = { blob, url: "" };
  };

  const updatePreview = () => {
    if (previewUrl) URL.revokeObjectURL(previewUrl);
    previewUrl = "";
    const hasPages = pages.length > 0;
    pageEmpty.hidden = hasPages;
    pageEditor.hidden = !hasPages;
    pageCount.textContent = `(${pages.length})`;
    saveButton.disabled = !hasPages;

    thumbnails.replaceChildren();
    pages.forEach((page, index) => {
      const item = document.createElement("li");
      const button = document.createElement("button");
      button.type = "button";
      button.className = `page-thumbnail${index === selectedIndex ? " is-selected" : ""}`;
      button.setAttribute("aria-label", `Preview page ${index + 1}`);
      button.setAttribute("aria-pressed", String(index === selectedIndex));
      const image = document.createElement("img");
      image.src = pageUrl(page);
      image.alt = "";
      const number = document.createElement("span");
      number.textContent = String(index + 1);
      button.append(image, number);
      button.addEventListener("click", () => {
        selectedIndex = index;
        cropMode = false;
        cropRect = null;
        updatePreview();
      });
      item.append(button);
      thumbnails.append(item);
    });

    if (hasPages && selectedIndex >= 0) {
      previewUrl = URL.createObjectURL(pages[selectedIndex].blob);
      preview.src = previewUrl;
      selectedPageLabel.textContent = `Page ${selectedIndex + 1}`;
    } else {
      preview.removeAttribute("src");
    }
    setCropMode(false);
  };

  const setCropMode = (enabled) => {
    cropMode = enabled;
    cropStart = null;
    cropRect = null;
    cropStage.classList.toggle("is-cropping", enabled);
    cropInstruction.hidden = !enabled;
    cropActions.hidden = !enabled;
    cropSelection.hidden = true;
    if (enabled) cropStage.scrollIntoView({ behavior: "smooth", block: "nearest" });
  };

  const cropPoint = (event) => {
    const bounds = preview.getBoundingClientRect();
    return {
      x: Math.max(0, Math.min(bounds.width, event.clientX - bounds.left)),
      y: Math.max(0, Math.min(bounds.height, event.clientY - bounds.top)),
    };
  };

  const showCropRect = () => {
    if (!cropRect) return;
    const imageBounds = preview.getBoundingClientRect();
    const stageBounds = cropStage.getBoundingClientRect();
    cropSelection.hidden = false;
    cropSelection.style.left = `${imageBounds.left - stageBounds.left + cropRect.left}px`;
    cropSelection.style.top = `${imageBounds.top - stageBounds.top + cropRect.top}px`;
    cropSelection.style.width = `${cropRect.width}px`;
    cropSelection.style.height = `${cropRect.height}px`;
  };

  cropStage.addEventListener("pointerdown", (event) => {
    if (!cropMode || event.target !== preview) return;
    event.preventDefault();
    cropStage.setPointerCapture(event.pointerId);
    cropStart = cropPoint(event);
    cropRect = { left: cropStart.x, top: cropStart.y, width: 0, height: 0 };
    showCropRect();
  });

  cropStage.addEventListener("pointermove", (event) => {
    if (!cropStart || !cropMode) return;
    const point = cropPoint(event);
    cropRect = {
      left: Math.min(cropStart.x, point.x),
      top: Math.min(cropStart.y, point.y),
      width: Math.abs(point.x - cropStart.x),
      height: Math.abs(point.y - cropStart.y),
    };
    showCropRect();
  });

  const endCropSelection = () => {
    cropStart = null;
    if (cropRect && (cropRect.width < 8 || cropRect.height < 8)) {
      cropRect = null;
      cropSelection.hidden = true;
    }
  };
  cropStage.addEventListener("pointerup", endCropSelection);
  cropStage.addEventListener("pointercancel", endCropSelection);

  const canvasBlob = (canvas) =>
    new Promise((resolve, reject) => {
      canvas.toBlob(
        (blob) => (blob ? resolve(blob) : reject(new Error("The edited page could not be created."))),
        "image/jpeg",
        0.92,
      );
    });

  const loadImage = (source) =>
    new Promise((resolve, reject) => {
      const image = new Image();
      image.onload = () => resolve(image);
      image.onerror = () => reject(new Error("The scanned page could not be opened."));
      image.src = source;
    });

  scanner.querySelector("[data-rotate]").addEventListener("click", async () => {
    if (selectedIndex < 0) return;
    try {
      const image = await loadImage(pageUrl(pages[selectedIndex]));
      const canvas = document.createElement("canvas");
      canvas.width = image.naturalHeight;
      canvas.height = image.naturalWidth;
      const context = canvas.getContext("2d");
      context.translate(canvas.width / 2, canvas.height / 2);
      context.rotate(Math.PI / 2);
      context.drawImage(image, -image.naturalWidth / 2, -image.naturalHeight / 2);
      setPageBlob(selectedIndex, await canvasBlob(canvas));
      updatePreview();
    } catch (error) {
      saveStatus.textContent = error.message;
      saveStatus.className = "scan-save-status is-error";
    }
  });

  scanner.querySelector("[data-crop-toggle]").addEventListener("click", () => {
    setCropMode(!cropMode);
  });
  scanner.querySelector("[data-crop-cancel]").addEventListener("click", () => setCropMode(false));
  scanner.querySelector("[data-crop-apply]").addEventListener("click", async () => {
    if (!cropRect || selectedIndex < 0) return;
    try {
      const bounds = preview.getBoundingClientRect();
      const image = await loadImage(pageUrl(pages[selectedIndex]));
      const scaleX = image.naturalWidth / bounds.width;
      const scaleY = image.naturalHeight / bounds.height;
      const left = Math.round(cropRect.left * scaleX);
      const top = Math.round(cropRect.top * scaleY);
      const width = Math.min(image.naturalWidth - left, Math.round(cropRect.width * scaleX));
      const height = Math.min(image.naturalHeight - top, Math.round(cropRect.height * scaleY));
      if (width <= 0 || height <= 0) throw new Error("Select an area within the page to crop.");
      const canvas = document.createElement("canvas");
      canvas.width = width;
      canvas.height = height;
      canvas.getContext("2d").drawImage(image, left, top, width, height, 0, 0, width, height);
      setPageBlob(selectedIndex, await canvasBlob(canvas));
      updatePreview();
    } catch (error) {
      saveStatus.textContent = error.message;
      saveStatus.className = "scan-save-status is-error";
    }
  });

  scanner.querySelector("[data-remove]").addEventListener("click", () => {
    if (selectedIndex < 0) return;
    if (pages[selectedIndex].url) URL.revokeObjectURL(pages[selectedIndex].url);
    pages.splice(selectedIndex, 1);
    selectedIndex = pages.length ? Math.min(selectedIndex, pages.length - 1) : -1;
    retakeIndex = -1;
    updatePreview();
  });

  scanner.querySelector("[data-retake]").addEventListener("click", () => {
    retakeIndex = selectedIndex;
    captureButton.lastChild.textContent = " Retake page";
    setCropMode(false);
    scanner.querySelector("[data-camera-stage]").scrollIntoView({ behavior: "smooth", block: "center" });
  });

  scanner.querySelector("[data-add-page]").addEventListener("click", () => {
    retakeIndex = -1;
    scanner.querySelector("[data-camera-stage]").scrollIntoView({ behavior: "smooth", block: "center" });
  });

  captureButton.addEventListener("click", async () => {
    if (!stream || !video.videoWidth || !video.videoHeight) return;
    if (retakeIndex < 0 && pages.length >= maxPages) {
      cameraMessage.textContent = `A document can contain up to ${maxPages} pages.`;
      return;
    }
    const canvas = document.createElement("canvas");
    canvas.width = video.videoWidth;
    canvas.height = video.videoHeight;
    canvas.getContext("2d").drawImage(video, 0, 0);
    try {
      const blob = await canvasBlob(canvas);
      if (retakeIndex >= 0) {
        setPageBlob(retakeIndex, blob);
        selectedIndex = retakeIndex;
        retakeIndex = -1;
        captureButton.lastChild.textContent = " Capture page";
      } else {
        pages.push({ blob, url: "" });
        selectedIndex = pages.length - 1;
      }
      updatePreview();
    } catch (error) {
      cameraMessage.textContent = error.message;
    }
  });

  facingButtons.forEach((button) => {
    button.addEventListener("click", () => setFacingMode(button.dataset.facing));
  });
  cameraSelect.addEventListener("change", () => {
    selectedDeviceId = cameraSelect.value;
    if (selectedDeviceId) startCamera();
  });
  scanner.querySelector("[data-camera-retry]").addEventListener("click", startCamera);

  saveForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!pages.length) {
      saveStatus.textContent = "Capture at least one page before saving.";
      saveStatus.className = "scan-save-status is-error";
      return;
    }
    const totalBytes = pages.reduce((sum, page) => sum + page.blob.size, 0);
    if (totalBytes > maxBytes) {
      saveStatus.textContent = "The scanned pages exceed the 15 MB limit. Remove or recapture pages at a lower resolution.";
      saveStatus.className = "scan-save-status is-error";
      return;
    }

    saveButton.disabled = true;
    saveStatus.textContent = "Preparing and processing your scanned PDF…";
    saveStatus.className = "scan-save-status";
    const formData = new FormData(saveForm);
    pages.forEach((page, index) => {
      formData.append("pages", page.blob, `page-${index + 1}.jpg`);
    });

    try {
      const response = await fetch(saveForm.action, {
        method: "POST",
        body: formData,
        credentials: "same-origin",
      });
      if (response.redirected) {
        window.location.assign(response.url);
        return;
      }
      if (!response.ok) throw new Error("The scanned document could not be saved. Please try again.");
      throw new Error("The server returned an unexpected response. Please try again.");
    } catch (error) {
      saveStatus.textContent = error.message || "The scanned document could not be saved. Check your connection and try again.";
      saveStatus.className = "scan-save-status is-error";
      saveButton.disabled = false;
    }
  });

  window.addEventListener("pagehide", () => {
    cameraRequestId += 1;
    if (stream) stream.getTracks().forEach((track) => track.stop());
    if (previewUrl) URL.revokeObjectURL(previewUrl);
    pages.forEach((page) => {
      if (page.url) URL.revokeObjectURL(page.url);
    });
  });

  facingMode = isMobile ? "environment" : "user";
  facingButtons.forEach((button) => {
    const active = button.dataset.facing === facingMode;
    button.classList.toggle("is-active", active);
    button.setAttribute("aria-pressed", String(active));
  });
  startCamera();
}
