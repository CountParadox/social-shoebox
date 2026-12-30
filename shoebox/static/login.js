"use strict";
const form = document.getElementById("form"), error = document.getElementById("error");
form.addEventListener("submit", async event => {
  event.preventDefault();
  const button = form.querySelector("button");
  button.disabled = true;
  error.textContent = "";
  try {
    const answer = await fetch("/login", {method: "POST", body: JSON.stringify(Object.fromEntries(new FormData(form)))});
    if (answer.ok) return location.replace("/" + location.hash);
    error.textContent = (await answer.json()).error;
  } catch {
    error.textContent = "Can't reach the server.";
  }
  button.disabled = false;
});
