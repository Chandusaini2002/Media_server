let globalAudio = null;
let currentPlayingFile = null;

// ================= SECTION SWITCH =================
function showSection(id) {
    document.querySelectorAll('.section').forEach(section => {
        section.style.display = 'none';
    });

    document.getElementById(id).style.display = 'block';
    window.scrollTo(0, 0);
}


// ================= OPEN WATCH =================
async function openWatch(src, title) {

    // Stop music if playing
    if (globalAudio) globalAudio.pause();

    showSection('watch');

    const video = document.getElementById('watchVideo');
    const watchTitle = document.getElementById('watchTitle');
    const videoViews = document.getElementById('videoViews');
    const videoDate = document.getElementById('videoDate');

    video.src = src;
    watchTitle.innerText = formatTitle(title);

    const filename = src.split('/').pop();

    // Prevent duplicate rapid view increase
    if (currentPlayingFile === filename) {
        video.play();
        return;
    }

    currentPlayingFile = filename;

    try {
        const response = await fetch(`/video_data/${filename}`);
        const data = await response.json();

        videoViews.innerText =
            Number(data.views).toLocaleString() + " views";

        // Safe date formatting
        if (data.upload_date) {
            const dateObj = new Date(data.upload_date);
            videoDate.innerText = dateObj.toDateString();
        } else {
            videoDate.innerText = "Unknown";
        }

    } catch (error) {
        console.error("Video data error:", error);
        videoViews.innerText = "0 views";
        videoDate.innerText = "Unknown";
    }

    video.play();
}


// ================= MUSIC PLAYER =================
function playMusic(src) {

    const video = document.getElementById('watchVideo');
    if (video) video.pause();

    if (!globalAudio) {
        globalAudio = new Audio();
        globalAudio.controls = true;
        document.getElementById("musicPlayer").appendChild(globalAudio);
    }

    globalAudio.src = src;
    globalAudio.play();
    document.getElementById("musicPlayer").style.display = "flex";
}


// ================= TITLE FORMATTER =================
function formatTitle(text) {

    let value = text.replace(/\n/g, "").substring(0, 30);
    let formatted = "";

    for (let i = 0; i < value.length; i++) {
        formatted += value[i];

        if ((i + 1) % 10 === 0 && i !== value.length - 1) {
            formatted += "\n";
        }
    }

    return formatted;
}


// ================= UPLOAD =================
document.getElementById('uploadForm')?.addEventListener('submit', async e => {
    e.preventDefault();
    await fetch('/upload', {
        method: 'POST',
        body: new FormData(e.target)
    });
    location.reload();
});


// ================= RENAME INPUT =================
document.getElementById("renameInput")?.addEventListener("input", function () {
    this.value = formatTitle(this.value);
});


// ================= SEARCH =================
function filterMedia(input, cardClass) {

    const filter = input.value.toLowerCase();
    const cards = document.querySelectorAll("." + cardClass);

    cards.forEach(card => {
        const title = card.innerText.toLowerCase();
        card.style.display = title.includes(filter) ? "block" : "none";
    });
}


// ================= AUTO FORMAT TITLES =================
document.addEventListener("DOMContentLoaded", function () {

    document.querySelectorAll(".video-title").forEach(el => {
        el.innerText = formatTitle(el.innerText);
    });

});
