const assistantForm = document.querySelector("#assistant-form");
const assistantMessages = document.querySelector("#assistant-messages");
const assistantStatus = document.querySelector("#assistant-status");
const assistantInput = document.querySelector("#assistant-question");
const voiceInputButton = document.querySelector("#voice-input");
const responseMode = document.querySelector("#assistant-response-mode");
const documentSelect = document.querySelector("#assistant-document");
const selectedDocumentInput = document.querySelector("#assistant-document-id");
const speechOutputAvailable =
  "speechSynthesis" in window && typeof SpeechSynthesisUtterance === "function";
const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;

function speakText(text) {
  if (!speechOutputAvailable) return false;
  window.speechSynthesis.cancel();
  const utterance = new SpeechSynthesisUtterance(text);
  utterance.lang = navigator.language || "en-US";
  window.speechSynthesis.speak(utterance);
  return true;
}

function addSpeechControl(article, text) {
  if (!speechOutputAvailable) return;
  const speakButton = document.createElement("button");
  speakButton.type = "button";
  speakButton.className = "speak-answer";
  speakButton.textContent = "Read aloud";
  speakButton.addEventListener("click", () => speakText(text));
  article.append(speakButton);
}

function updateSelectedDocument() {
  const hasSelection = Boolean(documentSelect?.value);
  if (selectedDocumentInput) selectedDocumentInput.value = documentSelect?.value || "";
  if (assistantSubmitButton) assistantSubmitButton.disabled = !hasSelection;
  if (voiceInputButton) voiceInputButton.disabled = !hasSelection || !SpeechRecognition;
}

const assistantSubmitButton = document.querySelector("#assistant-submit");
documentSelect?.addEventListener("change", updateSelectedDocument);
updateSelectedDocument();

function addMessage(role, text, sources = []) {
  const article = document.createElement("article");
  article.className = `chat-message chat-${role}`;
  const speaker = document.createElement("span");
  speaker.className = "chat-speaker";
  speaker.textContent = role === "user" ? "You" : "DOCUVISION";
  const paragraph = document.createElement("p");
  paragraph.textContent = text;
  article.append(speaker, paragraph);

  if (sources.length) {
    const sourceList = document.createElement("ul");
    sourceList.className = "chat-sources";
    for (const source of sources) {
      const item = document.createElement("li");
      const link = document.createElement("a");
      link.href = source.url;
      link.textContent = source.name;
      item.append(link);
      sourceList.append(item);
    }
    article.append(sourceList);
  }

  if (role === "assistant") addSpeechControl(article, text);

  assistantMessages.append(article);
  article.scrollIntoView({ behavior: "smooth", block: "nearest" });
  if (role === "assistant" && responseMode?.value === "voice") speakText(text);
}

if (speechOutputAvailable) {
  document.querySelectorAll(".chat-assistant").forEach((article) => {
    const answer = article.querySelector("p");
    if (answer) addSpeechControl(article, answer.textContent);
  });
} else if (responseMode) {
  responseMode.querySelector('option[value="voice"]').disabled = true;
}

if (assistantForm) {
  assistantForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const question = assistantInput.value.trim();
    if (!question) return;

    const submitButton = document.querySelector("#assistant-submit");
    submitButton.disabled = true;
    assistantStatus.textContent = "Searching your documents…";
    addMessage("user", question);

    try {
      const formData = new FormData(assistantForm);
      formData.set("question", question);
      const response = await fetch(assistantForm.action, {
        method: "POST",
        body: formData,
        headers: {
          Accept: "application/json",
          "X-CSRFToken": formData.get("csrf_token"),
        },
      });
      let result;
      try {
        result = await response.json();
      } catch {
        throw new Error("The server returned an unexpected response. Check the app output and try again.");
      }
      if (!response.ok) throw new Error(result.error || "The assistant could not answer.");
      addMessage("assistant", result.answer, result.sources);
      assistantInput.value = "";
      assistantStatus.textContent = responseMode?.value === "voice"
        ? "Answer ready. Speaking it aloud."
        : "Answer ready.";
    } catch (error) {
      assistantStatus.textContent = error.message || "The assistant is unavailable. Please try again.";
    } finally {
      submitButton.disabled = false;
      assistantInput.focus();
    }
  });
}

if (voiceInputButton && SpeechRecognition) {
  const recognition = new SpeechRecognition();
  recognition.lang = navigator.language || "en-US";
  recognition.interimResults = false;
  recognition.onstart = () => {
    voiceInputButton.disabled = true;
    voiceInputButton.setAttribute("aria-pressed", "true");
  };
  recognition.onresult = (event) => {
    assistantInput.value = event.results[0][0].transcript;
    assistantInput.focus();
    assistantStatus.textContent = "Speech captured. Review it, then ask.";
  };
  recognition.onerror = () => {
    assistantStatus.textContent = "Speech input was not available. You can type your question instead.";
  };
  recognition.onend = () => {
    voiceInputButton.disabled = false;
    voiceInputButton.setAttribute("aria-pressed", "false");
    if (assistantStatus.textContent === "Listening…") {
      assistantStatus.textContent = "No speech was captured. You can type your question instead.";
    }
  };
  voiceInputButton.addEventListener("click", () => {
    assistantStatus.textContent = "Listening…";
    try {
      recognition.start();
    } catch (error) {
      assistantStatus.textContent = "Speech input could not start. You can type your question instead.";
    }
  });
} else if (voiceInputButton) {
  voiceInputButton.disabled = true;
  voiceInputButton.title = "Speech recognition is not supported by this browser.";
}
