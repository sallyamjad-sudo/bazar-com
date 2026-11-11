
const booksGrid = document.getElementById("books-grid");
const bookCount = document.getElementById("book-count");
const statusMessage = document.getElementById("status-message");
const toast = document.getElementById("toast");

let activeTopic = "";
let toastTimer;

const coverStyles = {
    1: { title: "THE DOS GUIDE", symbol: "✦", color: "#192b36" },
    2: { title: "RPCs FOR NOOBS", symbol: "⌘", color: "#9b5947" },
    3: { title: "SURVIVING UNDERGRAD", symbol: "✳", color: "#577668" },
    4: { title: "COOKING FOR STUDENTS", symbol: "✷", color: "#a17f51" }
};

function showToast(message, isError = false) {
    clearTimeout(toastTimer);

    toast.textContent = message;
    toast.classList.toggle("error", isError);
    toast.classList.add("show");

    toastTimer = setTimeout(() => {
        toast.classList.remove("show");
    }, 4500);
}

function showError(message) {
    statusMessage.textContent = message;
    statusMessage.classList.add("visible");
}

function clearError() {
    statusMessage.textContent = "";
    statusMessage.classList.remove("visible");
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

    meta.append(price, stock);

    const buyButton = document.createElement("button");
    buyButton.className = "buy-button";
    buyButton.type = "button";
    buyButton.textContent = book.quantity > 0 ? "Buy Now ↗" : "Sold Out";
    buyButton.disabled = book.quantity <= 0;

    buyButton.addEventListener("click", () => {
        purchaseBook(book, buyButton);
    });

    details.append(category, title, meta, buyButton);
    card.append(coverArea, details);

    return card;
}

async function loadBooks(topic = activeTopic) {
    activeTopic = topic;
    clearError();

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

        const response = await fetch(endpoint);

        if (!response.ok) {
            throw new Error("Unable to load books. Please try again.");
        }

        const data = await response.json();
        const books = Array.isArray(data.books) ? data.books : [];

        booksGrid.replaceChildren();

        for (const book of books) {
            booksGrid.appendChild(createBookCard(book));
        }

        bookCount.textContent =
            `${books.length} book${books.length === 1 ? "" : "s"} available`;

        if (books.length === 0) {
            const emptyState = document.createElement("div");
            emptyState.className = "loading-state";
            emptyState.textContent = "No books found in this category.";
            booksGrid.appendChild(emptyState);
        }
    } catch (error) {
        booksGrid.replaceChildren();
        bookCount.textContent = "Collection unavailable";
        showError(error.message);
    }
}

async function purchaseBook(book, button) {
    button.disabled = true;
    button.textContent = "Processing...";

    // Keep the same request ID if the outcome is uncertain.
    const requestId = crypto.randomUUID();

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

        if (response.ok && result.order?.status === "confirmed") {
            showToast(`Successfully purchased "${book.title}"!`);
            await loadBooks();
            return;
        }

        if (result.order?.status === "rejected" || response.status === 409) {
            showToast("This book is out of stock.", true);
            await loadBooks();
            return;
        }

        showToast(
            result.error || "Could not complete purchase. Please try again.",
            true
        );

        await loadBooks();
    } catch (error) {
        showToast(
            "Connection problem. Purchase status may be unknown. Refresh stock before trying again.",
            true
        );

        await loadBooks();
    } finally {
        button.disabled = false;
        button.textContent = "Buy Now ↗";
    }
}

document.querySelectorAll(".filter-button").forEach(button => {
    button.addEventListener("click", () => {
        document.querySelectorAll(".filter-button").forEach(item => {
            item.classList.remove("active");
        });

        button.classList.add("active");
        loadBooks(button.dataset.topic);
    });
});

document.getElementById("refresh-books").addEventListener("click", () => {
    loadBooks();
});

loadBooks();
