const MAX_MB = 10;
const ALLOWED = ["image/png", "image/jpeg"];

const fileInput = document.getElementById("file");
const analyzeBtn = document.getElementById("analyzeBtn");
const errorBox = document.getElementById("error");
const loading = document.getElementById("loading");
const resultSection = document.getElementById("resultSection");
const baseImg = document.getElementById("baseImg");
const maskImg = document.getElementById("maskImg");
const slider = document.getElementById("opacity");

let selectedFile = null;

function showError(msg) {
  errorBox.textContent = msg;
  errorBox.hidden = !msg;
}

// validate the file as soon as the user picks it
fileInput.addEventListener("change", () => {
  showError("");
  resultSection.hidden = true;
  selectedFile = null;
  analyzeBtn.disabled = true;

  const file = fileInput.files[0];
  if (!file) return;

  if (!ALLOWED.includes(file.type)) {
    showError("Only PNG or JPG images are allowed.");
    return;
  }
  if (file.size > MAX_MB * 1024 * 1024) {
    showError("File is too large (max " + MAX_MB + " MB).");
    return;
  }

  selectedFile = file;
  analyzeBtn.disabled = false;
});

// upload -> predict -> show result
analyzeBtn.addEventListener("click", async () => {
  showError("");
  analyzeBtn.disabled = true;
  fileInput.disabled = true; // no file change while processing
  loading.hidden = false;

  try {
    const up = await uploadImage(selectedFile);
    const result = await predict(up.image_id);

    baseImg.src = URL.createObjectURL(selectedFile); // original image from the browser
    maskImg.src = fullUrl(result.mask_url);
    document.getElementById("area").textContent = fmt(result.area, "mm²");
    document.getElementById("volume").textContent = fmt(result.volume, "mm³");

    slider.value = 50;
    maskImg.style.opacity = 0.5;
    resultSection.hidden = false;
  } catch (e) {
    showError(e.message);
  } finally {
    loading.hidden = true;
    analyzeBtn.disabled = false;
    fileInput.disabled = false;
  }
});

// slider controls how visible the mask is
slider.addEventListener("input", () => {
  maskImg.style.opacity = slider.value / 100;
});
