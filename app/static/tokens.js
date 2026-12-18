// Copy the newly created API token to the clipboard (shown once).
(function () {
  var button = document.getElementById("copy-token");
  var field = document.getElementById("new-token-value");
  if (!button || !field) return;
  button.addEventListener("click", function () {
    field.select();
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(field.value).then(function () {
        button.textContent = "Copied";
      });
    } else {
      document.execCommand("copy");
      button.textContent = "Copied";
    }
  });
})();
