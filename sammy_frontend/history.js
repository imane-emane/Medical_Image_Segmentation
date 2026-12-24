const list = document.getElementById("list");
const loading = document.getElementById("loading");
const errorBox = document.getElementById("error");

async function loadHistory() {
  try {
    const items = await getHistory();

    if (items.length === 0) {
      list.textContent = "No predictions yet.";
      return;
    }

    // one card per past prediction
    items.forEach((item) => {
      const card = document.createElement("div");
      card.className = "card";
      card.innerHTML = `
        <div class="viewer">
          <img src="${fullUrl(item.image_url)}" alt="Original">
          <img src="${fullUrl(item.mask_url)}" alt="Mask">
        </div>
        <p>Area: <strong>${fmt(item.area, "mm²")}</strong></p>
        <p>Volume: <strong>${fmt(item.volume, "mm³")}</strong></p>
        <p class="hint">${new Date(item.created_at).toLocaleString()}</p>
      `;
      list.appendChild(card);
    });
  } catch (e) {
    errorBox.textContent = e.message;
    errorBox.hidden = false;
  } finally {
    loading.hidden = true;
  }
}

loadHistory();
