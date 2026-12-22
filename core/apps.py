"""Registry of supported platforms. Add a line here to add a coaching."""

# key -> (display name, api host, engine)  engine: 3 = live-course, 2 = folder, 0 = auto
# "verified" = host confirmed from a live public source; unmarked = carried over, run tools/verify_api.py
APPS: dict = {
    # --- host confirmed, engine unverified (not Appx/ClassX) ---
    "vidyagram": ("Vidyagram", "api.vidyagram.online", 0),
    "selectionway": ("Selection Way", "api.selectionway.com", 0),
    # --- Appx live course based ---
    "rwa": ("Rojgar with Ankit", "rozgarapinew.teachx.in", 3),  # verified
    "exampur": ("Exampur App", "exampurapi.classx.co.in", 3),
    "sscmaker": ("SSC Maker", "sscmakerexampreparationapi.classx.co.in", 3),
    "perfection": ("Perfection Academy", "perfectionacademyapi.appx.co.in", 3),
    "e1coaching": ("E1 Coaching", "e1coachingcenterapi.classx.co.in", 3),
    "samyak": ("Samyak", "samyakapi.classx.co.in", 3),
    "vjeducation": ("VJ Education", "vjeducationapi.appx.co.in", 3),
    "gyanbindu": ("Gyan Bindu", "gyanbinduapi.appx.co.in", 3),
    "dhananjay": ("Dhananjay IAS", "dhananjayiasacademyapi.classx.co.in", 3),
    "thinkssc": ("Think SSC", "thinksscapi.classx.co.in", 3),
    "ashishsingh": ("Ashish Singh Lectures", "ashishsinghlecturesapi.classx.co.in", 3),
    "tutorsadda": ("Tutors Adda", "tutorsaddaapi.classx.co.in", 3),
    "nimisha": ("Nimisha Bansal", "nimishabansalapi.appx.co.in", 3),
    "sachin": ("Sachin Academy", "sachinacademyapi.classx.co.in", 3),
    "acharya": ("Acharya Classes", "acharyaclassesapi.classx.co.in", 3),
    "targetplus": ("Target Plus Coaching", "targetpluscoachingapi.classx.co.in", 3),
    "winners": ("Winners Institute", "winnersinstituteapi.classx.co.in", 3),
    "ocean": ("Ocean Gurukul", "oceangurukulsapi.classx.co.in", 3),
    "mgconcept": ("MG Concept", "mgconceptapi.classx.co.in", 3),
    "yodha": ("Yodha", "yodhaappapi.classx.co.in", 3),
    "notebook": ("Note Book", "notebookapi.classx.co.in", 3),
    "spaceias": ("Space IAS", "spaceiasapi.classx.co.in", 3),
    "rgvikramjeet": ("RG Vikramjeet", "rgvikramjeetapi.akamai.net.in", 3),
    "vidyabihar": ("Vidya Vihar", "vidyabiharapi.teachx.in", 3),
    "nirman": ("Nirman IAS", "nirmaniasapi.classx.co.in", 3),
    "parmar": ("Parmar Academy", "parmaracademyapi.classx.co.in", 3),
    "neospark": ("Neo Spark", "neosparkapi.classx.co.in", 3),
    "mdclasses": ("MD Classes", "mdclassesapi.classx.co.in", 3),
    "nglearners": ("NG Learners", "nglearnersapi.classx.co.in", 3),
    "sscgurukul": ("SSC Gurukul", "ssggurukulapi.appx.co.in", 3),
    "armystudy": ("Army Study Live", "armystudyliveclassesapi.classx.co.in", 3),
    "sankalp": ("Sankalp", "sankalpclassesapi.classx.co.in", 3),
    "targetupsc": ("Target UPSC", "targetupscapi.classx.co.in", 3),
    "gkcafe": ("GK Cafe", "gkcafeapi.classx.co.in", 3),
    "officers": ("Officers Academy", "theofficersacademyapi.classx.co.in", 3),
    "rksir": ("RK Sir Official", "rksirofficialapi.classx.co.in", 3),
    "studymantra": ("Study Mantra", "studymantraapi.classx.co.in", 3),
    "sciencefun": ("Science Fun", "sciencefunapi.classx.co.in", 3),
    "growacademy": ("Grow Academy", "growacademyapi.classx.co.in", 3),
    "goalyaan": ("Goal Yaan", "goalyaanapi.appx.co.in", 3),
    "anilsiriti": ("Anil Sir ITI", "anilsiritiapi.classx.co.in", 3),
    "educationadda": ("Education Adda Plus", "educationaddaplusapi.classx.co.in", 3),
    "achievers": ("Achievers Academy", "achieversacademyapi.classx.co.in", 3),
    "commando": ("Commando Academy", "commandoacademyapi.appx.co.in", 3),
    "neetkakajee": ("Neet Kaka JEE", "neetkakajeeapi.classx.co.in", 3),
    "yesofficer": ("Yes Officer", "yesofficerapi.classx.co.in", 3),
    # --- Appx folder based ---
    "sahilsir": ("Quick Tricks Sahil Sir", "quicktrickssahilsirapi.classx.co.in", 2),
    "uclive": ("UC Live", "ucliveapi.classx.co.in", 2),
    "amansir": ("Aman Sir English", "amansirenglishapi.classx.co.in", 2),
}

DEDICATED = (
    ("ClassPlus", "classplus_"),
    ("Khan GS", "khan_"),
    ("Physics Wallah", "pw_"),
    ("Careerwill", "careerwill_"),
    ("Exampur Login", "exampur_"),
)

PER_PAGE = 8
PAGES = [list(APPS.items())[i : i + PER_PAGE] for i in range(0, len(APPS), PER_PAGE)] or [[]]
