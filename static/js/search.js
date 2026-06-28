const searchBox =
document.getElementById("searchBox");

const suggestions =
document.getElementById(
    "searchSuggestions"
);

searchBox.addEventListener(
    "input",
    function(){

        const q = this.value.trim();

        if(q.length === 0){

            suggestions.style.display="none";

            return;
        }

        fetch(
            "/search-suggestions?q="
            + encodeURIComponent(q)
        )

        .then(r=>r.json())

        .then(data=>{

            suggestions.innerHTML="";

            if(data.length===0){

                suggestions.style.display="none";

                return;
            }

            data.forEach(item=>{

                const div =
                document.createElement("div");

                div.className="search-item";

                let icon="🔍";

                if(item.type==="video")
                    icon="🎬";

                if(item.type==="music")
                    icon="🎵";

                if(item.type==="image")
                    icon="🖼";

                div.innerHTML=
                    icon+" "+item.title;

                div.onclick=()=>{

                    location.href=item.url;

                };

                suggestions.appendChild(div);

            });

            suggestions.style.display="block";

        });

    }
);

document.addEventListener(
    "click",
    function(e){

        if(!e.target.closest(".search-container")){

            suggestions.style.display="none";

        }

    }
);