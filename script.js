const menuToggle = document.querySelector(".menu-toggle");
const primaryNav = document.querySelector(".primary-nav");

if (menuToggle && primaryNav) {
  menuToggle.addEventListener("click", () => {
    const isOpen = menuToggle.getAttribute("aria-expanded") === "true";
    menuToggle.setAttribute("aria-expanded", String(!isOpen));
    menuToggle.setAttribute("aria-label", isOpen ? "Open navigation" : "Close navigation");
    primaryNav.classList.toggle("is-open", !isOpen);
  });
  primaryNav.addEventListener("click", (event) => {
    if (event.target.closest("a")) {
      menuToggle.setAttribute("aria-expanded", "false");
      menuToggle.setAttribute("aria-label", "Open navigation");
      primaryNav.classList.remove("is-open");
    }
  });
}

document.querySelectorAll("[data-year]").forEach((element) => {
  element.textContent = new Date().getFullYear();
});

// Count page views and distinct browser sessions without collecting IPs or user agents.
try {
  let visitorId = sessionStorage.getItem("vd-visitor-session");
  if (!visitorId) {
    visitorId = crypto.randomUUID();
    sessionStorage.setItem("vd-visitor-session", visitorId);
  }
  fetch("/api/visit", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ visitorId, path: location.pathname }),
    keepalive: true,
  }).catch(() => {});
} catch (_) {
  // Tracking is optional when storage is unavailable or the static preview has no backend.
}

const enquiryForm = document.querySelector("#enquiry-form");
if (enquiryForm) {
  enquiryForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!enquiryForm.reportValidity()) return;

    const formData = new FormData(enquiryForm);
    const enquiry = {
      name: formData.get("name"),
      email: formData.get("email"),
      company: formData.get("company"),
      interest: formData.get("interest"),
      message: formData.get("message") || "",
      consent: formData.get("consent") === "on",
    };
    const subject = encodeURIComponent(`Website enquiry — ${enquiry.interest}`);
    const body = encodeURIComponent(
      `Name: ${enquiry.name}\nEmail: ${enquiry.email}\nCompany: ${enquiry.company}\nArea of interest: ${enquiry.interest}\n\n${enquiry.message}`
    );
    const status = document.querySelector("#form-success");
    let emailSent = false;
    try {
      const response = await fetch("/api/inquiries", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(enquiry),
      });
      if (response.ok) {
        const result = await response.json();
        emailSent = result.emailSent === true;
      }
    } catch (_) {
      // Keep the mailto fallback usable on a static preview.
    }
    if (status) {
      status.textContent = emailSent
        ? "Your enquiry has been sent to Veridium Defence and saved in the admin panel."
        : "Your enquiry is saved in the admin panel. An email draft is opening for you to review and send.";
      status.hidden = false;
    }
    if (!emailSent) {
      window.location.href = `mailto:veridiumdefence@gmail.com?subject=${subject}&body=${body}`;
    }
    enquiryForm.reset();
  });
}

function makeReviewCard(review) {
  const article = document.createElement("article");
  article.className = "story-card";
  const stars = document.createElement("div");
  stars.className = "quote-stars";
  stars.setAttribute("aria-label", `${review.rating} out of 5 stars`);
  stars.textContent = "★".repeat(review.rating) + "☆".repeat(5 - review.rating);
  const quote = document.createElement("blockquote");
  quote.textContent = `“${review.body}”`;
  const author = document.createElement("div");
  author.className = "quote-author";
  const avatar = document.createElement("span");
  avatar.className = "author-avatar";
  avatar.textContent = review.name.split(/\s+/).map((part) => part[0]).join("").slice(0, 2).toUpperCase();
  const byline = document.createElement("div");
  const name = document.createElement("strong");
  name.textContent = review.name;
  const company = document.createElement("span");
  company.textContent = review.company || "Veridium Defence client";
  byline.append(name, company);
  author.append(avatar, byline);
  article.append(stars, quote, author);
  return article;
}

async function loadApprovedReviews() {
  try {
    const response = await fetch("/api/reviews");
    if (!response.ok) return;
    const { reviews } = await response.json();
    const list = document.querySelector("#published-reviews");
    if (list && reviews.length) {
      list.replaceChildren(...reviews.map(makeReviewCard));
    }
    const featured = document.querySelector("#homepage-review");
    if (featured && reviews.length) {
      const card = makeReviewCard(reviews[0]);
      featured.replaceChildren(...card.childNodes);
    }
  } catch (_) {
    // The public site remains usable if the API is unavailable.
  }
}
loadApprovedReviews();

const reviewForm = document.querySelector("#review-form");
if (reviewForm) {
  reviewForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!reviewForm.reportValidity()) return;
    const data = new FormData(reviewForm);
    const status = document.querySelector("#review-submit-status");
    try {
      const response = await fetch("/api/reviews", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name: data.get("name"),
          company: data.get("company") || "",
          rating: Number(data.get("rating")),
          body: data.get("body"),
          consent: data.get("consent") === "on",
        }),
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || "Review could not be submitted.");
      status.textContent = "Thanks for sharing your feedback. It is now waiting for team approval.";
      status.hidden = false;
      reviewForm.reset();
    } catch (error) {
      status.textContent = error.message || "We could not submit your review. Please try again later.";
      status.hidden = false;
    }
  });
}
