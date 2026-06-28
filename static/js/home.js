function openUploadModal(){

    document.getElementById(
        "uploadModal"
    ).style.display = "flex";
}

function closeUploadModal(){

    document.getElementById(
        "uploadModal"
    ).style.display = "none";
}

document.addEventListener(
    "DOMContentLoaded",
    () => {

        const form =
            document.getElementById(
                "videoUploadForm"
            );

        const fileInput =
            document.getElementById(
                "video_file"
            );

        fileInput.addEventListener(
            "change",
            function(){

                document.getElementById(
                    "selectedFile"
                ).innerText =
                    this.files.length
                    ? this.files[0].name
                    : "No file selected";
            }
        );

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
                    "/upload-video",
                    true
                );

                xhr.upload.onprogress =
                function(event){

                    if(event.lengthComputable){

                        const percent =
                            Math.round(
                                event.loaded /
                                event.total * 100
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

                    if(xhr.status === 200){

                        status.innerText =
                            "Upload Complete";

                        setTimeout(
                            () => location.reload(),
                            1000
                        );

                    }else{

                        status.innerText =
                            "Upload Failed";
                    }
                };

                xhr.send(formData);
            }
        );
    }
);
 

function trackView(filename, video){

    if(video.dataset.viewed)
        return;

    if(!video.duration)
        return;

    const percent =
        (video.currentTime / video.duration) * 100;

    if(percent >= 90){

        video.dataset.viewed = "true";

        fetch(
            "/view/" + encodeURIComponent(filename),
            {
                method:"POST"
            }
        )
        .then(response => response.json())
        .then(data => {

            const counter = video
                .closest(".video-card")
                .querySelector(".view-count");

            if(counter){

                let views = parseInt(
                    counter.dataset.views
                );

                views++;

                counter.dataset.views = views;

                counter.innerText =
                    `👁 ${views} views`;
            }

        })
        .catch(error => {

            console.log(error);

        });

    }

}

fileInput.addEventListener(
    "change",
    function(){

        if(this.files.length){

            const file = this.files[0];

            document.getElementById(
                "selectedFile"
            ).innerText = file.name;

            const title = file.name
                .replace(/\.[^/.]+$/, "")
                .substring(0, 30);

            document.getElementById(
                "video_title"
            ).value = title;
        }

    }
);


function deleteVideo(filename){

    const password =
        prompt(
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

                media_type:"videos",

                password:password

            })

        }
    )

    .then(r=>r.json())

    .then(data=>{

        if(data.status==="success"){

            alert("Video deleted.");

            location.reload();

        }else{

            alert(
                "Incorrect password."
            );

        }

    });

}