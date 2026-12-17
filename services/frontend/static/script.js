const booksGrid = document.getElementById("books-grid");
const bookCount = document.getElementById("book-count");
const statusMessage = document.getElementById("status-message");
const catalogSource = document.getElementById("catalog-source");
const toast = document.getElementById("toast");

let activeTopic = "";
let toastTimer;
let loadVersion = 0;

const pendingPurchases = new Map();
const inFlightPurchases = new Set();


// Preserve uncertain purchases across page refreshes
try {
    const saved = JSON.parse(
        sessionStorage.getItem("bazar-pending-purchases") || "{}"
    );

    for (const [bookId, requestId] of Object.entries(saved)) {
        if (typeof requestId === "string" && requestId) {
            pendingPurchases.set(Number(bookId), requestId);
        }
    }
} catch (error) {
    // The bookstore can still operate without session storage.
}


function savePendingPurchases() {
    try {
        sessionStorage.setItem(
            "bazar-pending-purchases",
            JSON.stringify(Object.fromEntries(pendingPurchases))
        );
    } catch (error) {
        // Keep pending request IDs in memory.
    }
}


const coverStyles = {
    1: {
        title: "THE DOS GUIDE",
        symbol: "✦",
        color: "#192b36"
    },
    2: {
        title: "RPCs FOR NOOBS",
        symbol: "⌘",
        color: "#9b5947"
    },
    3: {
        title: "SURVIVING COLLEGE",
        symbol: "✳",
        color: "#577668"
    },
    4: {
        title: "COOKING FOR STUDENTS",
        symbol: "✷",
        color: "#a17f51"
    },
    5: {
        title: "THE PROJECT GUIDE",
        symbol: "◈",
        color: "#466675"
    },
    6: {
        title: "THEORY CLASSES",
        symbol: "◇",
        color: "#796b85"
    },
    7: {
        title: "SPRING IN THE PIONEER VALLEY",
        symbol: "❋",
        color: "#718269"
    }
};


function showToast(message, isError = false) {
    clearTimeout(toastTimer);

    toast.textContent = message;
    toast.classList.toggle("error", isError);
    toast.classList.add("show");

    toastTimer = setTimeout(() => {
        toast.classList.remove("show");
    }, 5000);
}


function showError(message) {
    statusMessage.textContent = message;
    statusMessage.classList.add("visible");
}


function clearError() {
    statusMessage.textContent = "";
    statusMessage.classList.remove("visible");
}


function formatWorker(worker) {
    if (worker === "primary") return "Primary";
    if (worker === "replica") return "Replica";
    if (worker === "cache") return "Frontend Cache";

    return "Unknown";
}


function updateStock(stock, book) {
    stock.className = "stock";

    if (book.quantity <= 0) {
        stock.classList.add("out");
        stock.textContent = "Out of Stock";

    } else if (book.quantity <= 3) {
        stock.classList.add("low");
        stock.textContent = `Only ${book.quantity} left`;

    } else {
        stock.textContent = `${book.quantity} in stock`;
    }
}


function updateBuyButton(button, book) {

    if (inFlightPurchases.has(book.id)) {
        button.disabled = true;
        button.textContent = "Processing...";

    } else if (pendingPurchases.has(book.id)) {
        button.disabled = false;
        button.textContent = "Retry Purchase ↗";

    } else {
        button.disabled = book.quantity <= 0;

        button.textContent = book.quantity > 0
            ? "Buy Now ↗"
            : "Sold Out";
    }
}


function createBookCard(book) {

    const card = document.createElement("article");
    card.className = "book-card";

    const coverArea = document.createElement("div");
    coverArea.className = "book-cover-area";

    const cover = document.createElement("div");
    cover.className = "book-cover";

    const style = coverStyles[book.id] || {
        title: "BAZAR COLLECTION",
        symbol: "✦",
        color: "#192b36"
    };

    cover.style.backgroundColor = style.color;

    const coverLabel = document.createElement("small");
    coverLabel.textContent = "BAZAR EDITION";

    const coverTitle = document.createElement("strong");
    coverTitle.textContent = style.title;

    const coverSymbol = document.createElement("span");
    coverSymbol.textContent = style.symbol;

    cover.append(coverLabel, coverTitle, coverSymbol);

    coverArea.appendChild(cover);

    const details = document.createElement("div");
    details.className = "book-details";

    const category = document.createElement("div");
    category.className = "book-category";
    category.textContent = book.topic;

    const title = document.createElement("h3");
    title.className = "book-title";
    title.textContent = book.title;

    const meta = document.createElement("div");
    meta.className = "book-meta";

    const price = document.createElement("span");
    price.className = "book-price";
    price.textContent = `$${Number(book.price).toFixed(2)}`;

    const stock = document.createElement("span");

    updateStock(stock, book);

    meta.append(price, stock);

    const detailsButton = document.createElement("button");
    detailsButton.className = "details-button";
    detailsButton.type = "button";
    detailsButton.textContent = "View Details";

    const buyButton = document.createElement("button");
    buyButton.className = "buy-button";
    buyButton.type = "button";

    updateBuyButton(buyButton, book);

    const actions = document.createElement("div");
    actions.className = "book-action-group";

    actions.append(detailsButton, buyButton);

    const sourceInfo = document.createElement("div");
    sourceInfo.className = "book-source-info";
    sourceInfo.setAttribute("role", "status");
    sourceInfo.hidden = true;

    if (pendingPurchases.has(book.id)) {
        sourceInfo.hidden = false;
        sourceInfo.textContent =
            "Previous purchase outcome unknown. Retry safely.";
    }

    detailsButton.addEventListener("click", async () => {

        detailsButton.disabled = true;
        detailsButton.textContent = "Checking...";

        try {
            const response = await fetch(
                `/info/${book.id}`,
                { cache: "no-store" }
            );

            if (!response.ok) {
                throw new Error("Book information unavailable.");
            }

            const updated = await response.json();

            Object.assign(book, updated);

            price.textContent =
                `$${Number(book.price).toFixed(2)}`;

            updateStock(stock, book);
            updateBuyButton(buyButton, book);

            const cacheState =
                response.headers.get("X-Cache") || "UNKNOWN";

            const worker =
                response.headers.get("X-Catalog-Worker");

            sourceInfo.hidden = false;
            sourceInfo.replaceChildren();

            const badge = document.createElement("span");

            badge.className = "cache-indicator";

            badge.classList.add(
                cacheState === "HIT" ? "hit" : "miss"
            );

            badge.textContent = `Cache ${cacheState}`;

            const source = document.createElement("span");

            source.textContent = worker === "cache"
                ? "Served from memory"
                : `Catalog: ${formatWorker(worker)}`;

            sourceInfo.append(badge, source);

        } catch (error) {

            showToast(error.message, true);

        } finally {

            detailsButton.disabled = false;
            detailsButton.textContent = "View Details";
        }
    });

    buyButton.addEventListener("click", () => {
        purchaseBook(book, buyButton);
    });

    details.append(
        category,
        title,
        meta,
        actions,
        sourceInfo
    );

    card.append(coverArea, details);

    return card;
}


async function loadBooks(topic = activeTopic) {

    activeTopic = topic;

    const currentVersion = ++loadVersion;

    clearError();

    catalogSource.textContent = "";

    booksGrid.innerHTML = `
        <div class="loading-state">
            <div class="spinner"></div>
            <p>Loading our collection...</p>
        </div>
    `;

    try {

        const endpoint = topic
            ? `/books?topic=${encodeURIComponent(topic)}`
            : "/books";

        const response = await fetch(endpoint, {
            cache: "no-store"
        });

        if (!response.ok) {
            throw new Error(
                "Unable to load books. Please try again."
            );
        }

        const data = await response.json();

        if (currentVersion !== loadVersion) return;

        const books = Array.isArray(data.books)
            ? data.books
            : [];

        const worker = response.headers.get(
            "X-Catalog-Worker"
        );

        catalogSource.textContent =
            `Collection served by Catalog ${formatWorker(worker)}`;

        booksGrid.replaceChildren();

        for (const book of books) {
            booksGrid.appendChild(createBookCard(book));
        }

        bookCount.textContent =
            `${books.length} book${books.length === 1 ? "" : "s"} available`;

        if (books.length === 0) {

            const emptyState = document.createElement("div");

            emptyState.className = "loading-state";

            emptyState.textContent =
                "No books found in this category.";

            booksGrid.appendChild(emptyState);
        }

    } catch (error) {

        if (currentVersion !== loadVersion) return;

        booksGrid.replaceChildren();

        bookCount.textContent = "Collection unavailable";

        showError(error.message);
    }
}


async function purchaseBook(book, button) {

    if (inFlightPurchases.has(book.id)) return;

    let requestId = pendingPurchases.get(book.id);

    if (!requestId) {

        requestId = crypto.randomUUID();

        pendingPurchases.set(book.id, requestId);

        savePendingPurchases();
    }

    inFlightPurchases.add(book.id);

    updateBuyButton(button, book);

    try {

        const response = await fetch("/purchase", {

            method: "POST",

            headers: {
                "Content-Type": "application/json"
            },

            body: JSON.stringify({
                request_id: requestId,
                book_id: book.id,
                quantity: 1
            })
        });

        const result = await response.json();

        const worker = formatWorker(
            response.headers.get("X-Order-Worker")
        );

        if (
            response.ok &&
            result.order?.status === "confirmed"
        ) {

            pendingPurchases.delete(book.id);
            savePendingPurchases();

            showToast(
                `Purchased "${book.title}" · Order ${worker}`
            );

        } else if (
            result.order?.status === "rejected"
        ) {

            pendingPurchases.delete(book.id);
            savePendingPurchases();

            showToast(
                result.error ||
                `Purchase rejected · Order ${worker}`,
                true
            );

        } else {

            showToast(
                "Purchase not confirmed. Retry with the same request ID.",
                true
            );
        }

    } catch (error) {

        showToast(
            "Connection problem. Use Retry Purchase to check the same order.",
            true
        );

    } finally {

        inFlightPurchases.delete(book.id);

        updateBuyButton(button, book);

        await loadBooks();
    }
}


document.querySelectorAll(".filter-button").forEach(button => {

    button.addEventListener("click", () => {

        document.querySelectorAll(".filter-button")
            .forEach(item => {
                item.classList.remove("active");
            });

        button.classList.add("active");

        loadBooks(button.dataset.topic);
    });
});


document.getElementById("refresh-books")
    .addEventListener("click", () => {
        loadBooks();
    });


loadBooks();