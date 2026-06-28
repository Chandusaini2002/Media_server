let currentIndex = 0;
let imageList = [];

/* ===========================
   COLLECT IMAGES
=========================== */
window.onload = () => {

    imageList = Array.from(
        document.querySelectorAll(
            "#gallery img"
        )
    );
};


/* ===========================
   OPEN VIEWER
=========================== */
function openViewer(src){

    document.getElementById(
        "viewer"
    ).style.display = "flex";

    document.getElementById(
        "viewerImg"
    ).src = src;

    currentIndex = imageList.findIndex(
        img => img.src === src
    );
}


/* ===========================
   CLOSE VIEWER
=========================== */
function closeViewer(){

    document.getElementById(
        "viewer"
    ).style.display = "none";
}


/* ===========================
   NEXT IMAGE
=========================== */
function nextImage(){

    if(imageList.length === 0) return;

    currentIndex =
        (currentIndex + 1)
        % imageList.length;

    document.getElementById(
        "viewerImg"
    ).src =
        imageList[currentIndex].src;
}


/* ===========================
   PREVIOUS IMAGE
=========================== */
function prevImage(){

    if(imageList.length === 0) return;

    currentIndex =
        (currentIndex - 1 +
        imageList.length)
        % imageList.length;

    document.getElementById(
        "viewerImg"
    ).src =
        imageList[currentIndex].src;
}


/* ===========================
   OPEN UPLOAD MODAL
=========================== */
function openUploadModal(){

    document.getElementById(
        "uploadModal"
    ).style.display = "flex";
}


/* ===========================
   CLOSE UPLOAD MODAL
=========================== */
function closeUploadModal(){

    document.getElementById(
        "uploadModal"
    ).style.display = "none";
}


/* ===========================
   PAGE READY
=========================== */
document.addEventListener(
    "DOMContentLoaded",
    () => {

        const form =
            document.getElementById(
                "imageUploadForm"
            );

        const fileInput =
            document.getElementById(
                "image_file"
            );

        /* SHOW FILE NAME */
        if(fileInput){

            fileInput.addEventListener(
                "change",
                function(){

                    const fileName =
                        this.files.length
                        ? this.files[0].name
                        : "No file selected";

                    document.getElementById(
                        "selectedFile"
                    ).innerText =
                        fileName;
                }
            );
        }

        /* UPLOAD IMAGE */
        if(form){

            form.addEventListener(
                "submit",
                function(e){

                    e.preventDefault();

                    const formData =
                        new FormData(this);

                    const xhr =
                        new XMLHttpRequest();

                    xhr.open(
                        "POST",
                        "/upload-image",
                        true
                    );

                    xhr.upload.onprogress =
                    function(event){

                        if(
                            event.lengthComputable
                        ){

                            const percent =
                                Math.round(
                                    (
                                        event.loaded /
                                        event.total
                                    ) * 100
                                );

                            const bar =
                                document.getElementById(
                                    "progressBar"
                                );

                            bar.style.width =
                                percent + "%";

                            bar.innerText =
                                percent + "%";
                        }
                    };

                    xhr.onload =
                    function(){

                        const status =
                            document.getElementById(
                                "uploadStatus"
                            );

                        if(
                            xhr.status === 200
                        ){

                            status.innerText =
                                "Upload Complete";

                            setTimeout(
                                () => {
                                    location.reload();
                                },
                                1000
                            );

                        }else{

                            status.innerText =
                                "Upload Failed";
                        }
                    };

                    xhr.send(
                        formData
                    );
                }
            );
        }
    }
);


function deleteImage(filename){

    const password = prompt(
        "Enter admin password"
    );

    if(password === null)
        return;

    fetch(
        "/delete",
        {
            method:"POST",

            headers:{
                "Content-Type":"application/json"
            },

            body:JSON.stringify({

                filename:filename,

                media_type:"images",

                password:password

            })

        }
    )

    .then(r => r.json())

    .then(data => {

        if(data.status === "success"){

            alert("Image deleted.");

            location.reload();

        }else{

            alert("Incorrect password.");

        }

    })

    .catch(error => {

        console.log(error);

        alert("Delete failed.");

    });

}