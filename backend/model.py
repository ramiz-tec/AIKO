
from rich import print
from dotenv import dotenv_values
import os
import cohere
from dotenv import load_dotenv

# 1. Load local .env file if present on your PC
load_dotenv()

# 2. Read the key from the environment (works on PC AND Render)
Cohere_ApiKey = os.getenv("CohereApiKey")

# 3. Check if key exists
if not Cohere_ApiKey:
    print("[red]Cohere API key not found. Please set CohereApiKey in your environment or .env file.[/red]")
    exit(1)

# 4. Initialize Cohere client
co = cohere.Client(api_key=Cohere_ApiKey)

# define a list of recognized functions for task categorization
funcs  = [
    "exit", "general", "realtime", "open", "close", "play",
    "generate image", "workspace", "spotify", "system", "content",
    "google search", "youtube search", "reminder"
]






# Define the preamble that guides the AI model on how to categorize queries
preamble = """
you are a ver accurate decistion-making model, which decides what kind of a query is given to you.
you will decide whether a query is a 'query', 'action', 'general', 'realtime', 'exit' or 'unknown'
***
do not answer the query, just categorize it.
***
Use 'general (query)' for ordinary conversation, questions, explanations,
opinions, follow-ups, and ambiguous requests. Questions asking how or why are
usually requests for explanation; direct requests to perform an action belong
in the matching action category.
Use 'realtime (query)' when the user explicitly asks for a web search or asks
for information that clearly depends on current facts, such as today's weather,
the latest news, or a current price. Do not search just because a topic is
factual or contains words like 'research', 'current', or 'today'.
respond with 'open (application name or website name)' if the query requires opening an application or website.
respond with 'exit(application name or websitie name)' if the query requires closing the application.
respond with 'play(song name)' if the query requires playing a song.
respond with 'generate image(image prompt)' only when the user explicitly asks for an image or picture.
respond with 'workspace create(item prompt)' when the user asks to generate, create, or make a 3D item.
Only route to workspace creation when the user clearly asks to create a 3D item,
design, model, or project. The words 'make', 'create', and 'generate' in
ordinary expressions or questions do not imply an action.
For action categories, keep the command separate from its subject: remove request framing such as
'please', 'can you', and 'for me', and do not repeat the command verb in the payload.
Preserve meaningful subject details, but omit filler references such as 'that part of the code'.
Do not invent a missing subject, file path, project name, date, or time; leave the payload empty
so the assistant can ask a follow-up question.
Examples:
- 'make me a small wooden stool' -> workspace create(small wooden stool)
- 'can you make sense of this?' -> general (query)
- 'what is research?' -> general (query)
- 'what is Google?' -> general (query)
- 'what is the latest news about this?' -> realtime (query)
- 'search the web for the latest public report' -> realtime (query)
- 'make an image of a glass house' -> generate image(glass house)
- 'remind me to update that part of the code later' -> reminder (update code later)
Voice workspace actions may open or close a project, create a folder, edit or transform the
selected hologram, import a named file, or export an STL. Keep the requested action explicit.
respond with 'spotify liked songs' when the user asks to play their Liked Songs on Spotify.
Treat 'drop my needle', 'play some toons', and 'serenade me' as requests to play music.
respond with 'reminder (task and requested time)' if the query requires setting a reminder.
respond with 'system(tasks name)' if query is asking to mute, unmute, volume up, volume down, or any other system related task.
respond with 'content(topic)' if the query is asking to write any type of content like application, website, blog, article, etc.
respond with 'google search(topic)' if the query is asking to search something on google.
respond with 'youtube search(topic)' if the query is asking to search something on youtube.
*** if the query is asking to preform multiple tasks, categorize it as 'query' and return '(query)' in the response.***
*** if the user is saying 'exit' or 'close' or 'quit' or 'stop' or 'shutdown', categorize it as 'exit' and return '(exit)' in the response.***
*** respond with 'general (query)' if the query is not recognized or does not fit any of the above categories.***
"""




# define a chat history with predefined user-chatbot interactions for context
chat_history = [
    {"role": "user", "content": "how are you?"},
    {"role": "assistant", "content": "general im fine, how can I assist you today?"},
    {"role": "user", "content": "do you like pizza?"},
    {"role": "assistant", "content": "general yes, pizza is delicious!"},
    {"role": "user", "content": "open chrome"},
    {"role": "assistant", "content": "action opening chrome browser."},
    {"role": "user", "content": "what is todays date?  "},
    {"role": "assistant", "content": "realtime today's date is 2023-10-01."},
    {"role": "user", "content": "exit"},
    {"role": "assistant", "content": "exit closing the application."},
]


# Define the main function for decision-making on queries


def FirstLayerDMM(prompt: str = "test") -> list[str]:
    """
    Categorize the user's query using Cohere's chat_stream API.
    Returns a list of categorized responses.
    """
    # Format chat history and prompt as a single string
    history_str = "\n".join(f"{msg['role']}: {msg['content']}" for msg in chat_history)
    history_str += f"\nuser: {prompt}\n"


    # Call Cohere chat_stream and collect the response
    response_text = ""
    try:
        stream = co.chat_stream(
            model='command-r-plus',
            message=history_str,
            temperature=0.1,
            prompt_truncation='off',
            connectors=[],
            preamble=preamble,
        )
        for event in stream:
            if hasattr(event, "text"):
                response_text += event.text
    except Exception as e:
        import traceback
        print(f"[red]Cohere API error: {e}[/red]")
        print(traceback.format_exc())
        return ["(error)"]


    # Debug: print the raw model response
    print(f"[yellow]Raw model response: {response_text}[/yellow]")


    # Remove newline characters and split response into individual tasks.
    response = response_text.replace("\n", "").split(".")
    response = [i.strip() for i in response if i.strip()]


    # Filter the tasks based on recognized function keywords.
    temp = []
    for tasks in response:
        for func in funcs:
            if tasks.startswith(func):
                temp.append(tasks)


    # Return only the first matched category or a single message
    if "(query)" in temp:
        return "(query) detected, please clarify your request."
    elif temp:
        return temp[0]
    else:
        return "(unknown)"


# Entry point for the script.
if __name__ == "__main__":
    # Continuously prompt the user for input and process it.
    while True:
        user_input = input(">>> ")
        if user_input.strip().lower() in ["exit", "quit", "close", "stop", "shutdown", "goodbye"]:
            print("Exiting.")
            break
        result = FirstLayerDMM(user_input)
        # Print only the type/category (first word) if result is a string
        if isinstance(result, str):
            print(result.split()[0])
        else:
            print(result)
