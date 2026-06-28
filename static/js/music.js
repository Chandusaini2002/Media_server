// ======================================================
// OPEN VIDEO
// ======================================================
function openWatch(videoSrc, filename) {
    window.open(videoSrc, "_blank");
}


// ======================================================
// MUSIC PLAYER
// ======================================================
function playMusic(src) {
    const player = document.getElementById("musicPlayer");
    player.style.display = "flex";
    player.innerHTML = `
        <audio controls autoplay style="width:70%">
            <source src="${src}" type="audio/mpeg">
        </audio>
    `;
}


// ======================================================
// SEARCH FILTER
// ======================================================
function filterMedia(input, className) {
    const filter = input.value.toLowerCase();
    const items = document.getElementsByClassName(className);

    for(let i = 0; i < items.length; i++){
        let text = items[i].innerText.toLowerCase();
        items[i].style.display = text.includes(filter) ? "" : "none";
    }
}


// ======================================================
// UPLOAD MODAL INTERACTIONS (NEW)
// ======================================================
const uploadModal = document.getElementById('uploadModal');
const openModalBtn = document.getElementById('openModalBtn');
const closeModalBtn = document.getElementById('closeModalBtn');

// Open Modal when floating button is clicked
if (openModalBtn && uploadModal) {
    openModalBtn.addEventListener('click', () => {
        uploadModal.style.display = 'flex';
    });
}

// Close Modal when (X) button is clicked
if (closeModalBtn && uploadModal) {
    closeModalBtn.addEventListener('click', () => {
        uploadModal.style.display = 'none';
    });
}

// Close Modal if user clicks anywhere on the dark background overlay
window.addEventListener('click', (event) => {
    if (uploadModal && event.target === uploadModal) {
        uploadModal.style.display = 'none';
    }
});


// ======================================================
// MUSIC UPLOAD WITH PROGRESS BAR
// ======================================================
const uploadForm = document.getElementById("uploadForm");

if(uploadForm){
    uploadForm.addEventListener("submit", function(e){
        e.preventDefault();

        // FORM DATA
        const formData = new FormData(uploadForm);

        // PROGRESS ELEMENTS
        const progressBar = document.getElementById("progressBar");
        const progressContainer = document.querySelector(".progress-container");
        const status = document.getElementById("uploadStatus");

        // Show the progress bar container when upload begins
        if (progressContainer) {
            progressContainer.style.display = "block";
        }

        // AJAX REQUEST
        const xhr = new XMLHttpRequest();
        xhr.open("POST", "/upload-music", true);

        // ==================================================
        // UPLOAD PROGRESS
        // ==================================================
        xhr.upload.onprogress = function(e){
            if(e.lengthComputable){
                const percent = Math.round((e.loaded / e.total) * 100);
                
                if (progressBar) {
                    progressBar.style.width = percent + "%";
                    progressBar.innerText = percent + "%";
                }
            }
        };

        // ==================================================
        // UPLOAD COMPLETE
        // ==================================================
        xhr.onload = function(){
            if(xhr.status === 200){
                status.innerText = "Upload Successful ✅";

                // RESET FORM
                uploadForm.reset();

                // RELOAD PAGE AFTER 1 SECOND
                setTimeout(() => {
                    location.reload();
                }, 1000);

            }else{
                status.innerText = "Upload Failed ❌";
            }
        };

        // ==================================================
        // START UPLOAD
        // ==================================================
        xhr.send(formData);
    });
}

function deleteMusic(filename){

    const password = prompt(
        "Enter admin password"
    );

    if(password === null)
        return;

    fetch("/delete",{

        method:"POST",

        headers:{
            "Content-Type":"application/json"
        },

        body:JSON.stringify({

            filename:filename,

            media_type:"music",

            password:password

        })

    })

    .then(r => r.json())

    .then(data => {

        if(data.status === "success"){

            alert("Music deleted.");

            location.reload();

        }else{

            alert("Incorrect password.");

        }

    })

    .catch(() => {

        alert("Delete failed.");

    });

}