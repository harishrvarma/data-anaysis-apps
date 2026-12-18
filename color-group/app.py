import os
import streamlit as st
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

# Page configuration
st.set_page_config(
    page_title="NVIDIA Nemotron Chat Assistant",
    page_icon="🤖",
    layout="wide",
    initial_sidebar_state="expanded"
)

# Custom modern styling
st.markdown("""
<style>
    /* Header styling */
    .main-header {
        font-size: 2.2rem;
        font-weight: 700;
        background: linear-gradient(90deg, #76b900 0%, #00b4d8 100%);
        -webkit-background-clip: text;
        -webkit-text-fill-color: transparent;
        margin-bottom: 0.2rem;
    }
    .sub-header {
        font-size: 1rem;
        color: #888888;
        margin-bottom: 1.5rem;
    }
    .model-badge {
        display: inline-block;
        background-color: rgba(118, 185, 0, 0.15);
        color: #76b900;
        border: 1px solid rgba(118, 185, 0, 0.3);
        padding: 4px 10px;
        border-radius: 12px;
        font-size: 0.82rem;
        font-weight: 600;
        margin-bottom: 1rem;
    }
    /* Chat bubbles */
    .stChatMessage {
        border-radius: 12px;
        margin-bottom: 8px;
    }
</style>
""", unsafe_allow_html=True)

# ----------------- SIDEBAR CONFIGURATION -----------------
with st.sidebar:
    st.image("https://upload.wikimedia.org/wikipedia/commons/2/21/Nvidia_logo.svg", width=140)
    st.title("⚙️ Model Settings")
    
    provider = st.selectbox(
        "API Provider",
        ["Hugging Face Inference API", "NVIDIA NIM / OpenAI-compatible API"],
        help="Select how you want to connect to the model."
    )
    
    default_model = "nvidia/NVIDIA-Nemotron-3-Ultra-550B-A55B-NVFP4"
    model_name = st.text_input("Model ID", value=default_model, help="Hugging Face Model ID or NIM Model Name")
    
    if provider == "Hugging Face Inference API":
        env_hf_token = os.getenv("HF_TOKEN", "")
        hf_token = st.text_input(
            "Hugging Face Token (HF_TOKEN)",
            value=env_hf_token,
            type="password",
            help="Get your free access token at https://huggingface.co/settings/tokens"
        )
        api_key = hf_token
        custom_base_url = None
    else:
        env_api_key = os.getenv("OPENAI_API_KEY", os.getenv("NVIDIA_API_KEY", ""))
        env_base_url = os.getenv("OPENAI_BASE_URL", "https://integrate.api.nvidia.com/v1")
        custom_base_url = st.text_input("API Base URL", value=env_base_url)
        api_key = st.text_input("API Key", value=env_api_key, type="password")
    
    st.divider()
    st.subheader("🎛️ Generation Parameters")
    system_prompt = st.text_area(
        "System Prompt",
        value="You are a helpful, expert AI assistant powered by NVIDIA Nemotron. Provide clear, accurate, and structured answers.",
        height=100
    )
    temperature = st.slider("Temperature", min_value=0.0, max_value=1.0, value=0.7, step=0.05)
    max_tokens = st.slider("Max Output Tokens", min_value=128, max_value=4096, value=1024, step=128)
    top_p = st.slider("Top-p (Nucleus Sampling)", min_value=0.0, max_value=1.0, value=0.9, step=0.05)
    
    st.divider()
    if st.button("🗑️ Clear Chat History", use_container_width=True):
        st.session_state.messages = []
        st.rerun()

# ----------------- CHAT STATE MANAGEMENT -----------------
if "messages" not in st.session_state:
    st.session_state.messages = [
        {"role": "assistant", "content": "Hello! I am your AI assistant powered by **NVIDIA Nemotron 3 Ultra 550B**. How can I help you today?"}
    ]

# ----------------- MAIN UI -----------------
st.markdown('<div class="main-header">NVIDIA Nemotron Chat</div>', unsafe_allow_html=True)
st.markdown(f'<div class="model-badge">🚀 Active Model: {model_name}</div>', unsafe_allow_html=True)
st.markdown('<div class="sub-header">Ask questions, analyze tasks, solve coding challenges, and brainstorm ideas.</div>', unsafe_allow_html=True)

# Display chat messages
for msg in st.session_state.messages:
    with st.chat_message(msg["role"]):
        st.markdown(msg["content"])

# Function to query Hugging Face Inference API
def stream_hf_response(messages, token, model, sys_prompt, temp, max_toks, p):
    from huggingface_hub import InferenceClient
    
    client = InferenceClient(token=token if token else None)
    
    formatted_messages = [{"role": "system", "content": sys_prompt}]
    for m in messages:
        formatted_messages.append({"role": m["role"], "content": m["content"]})
    
    try:
        response_stream = client.chat_completion(
            messages=formatted_messages,
            model=model,
            max_tokens=max_toks,
            temperature=temp,
            top_p=p,
            stream=True
        )
        for chunk in response_stream:
            delta = chunk.choices[0].delta.content
            if delta:
                yield delta
    except Exception as e:
        error_msg = str(e)
        if "Authorization" in error_msg or "401" in error_msg or "token" in error_msg.lower():
            yield f"⚠️ **Authentication Error**: Please provide a valid Hugging Face Token in the sidebar or `.env` file.\n\n*Details: {error_msg}*"
        elif "Model" in error_msg and "loading" in error_msg.lower():
            yield f"⏳ **Model is currently loading on Hugging Face servers**. Please wait 1-2 minutes and try again.\n\n*Details: {error_msg}*"
        else:
            yield f"❌ **Error communicating with model endpoint**:\n```\n{error_msg}\n```\n\n*Note: NVIDIA Nemotron 550B requires Hugging Face Pro/Dedicated Endpoint or NVIDIA NIM API credentials.*"

# Function to query OpenAI / NVIDIA NIM API
def stream_openai_response(messages, key, base_url, model, sys_prompt, temp, max_toks, p):
    from openai import OpenAI
    
    client = OpenAI(api_key=key, base_url=base_url)
    
    formatted_messages = [{"role": "system", "content": sys_prompt}]
    for m in messages:
        formatted_messages.append({"role": m["role"], "content": m["content"]})
        
    try:
        response_stream = client.chat.completions.create(
            model=model,
            messages=formatted_messages,
            temperature=temp,
            max_tokens=max_toks,
            top_p=p,
            stream=True
        )
        for chunk in response_stream:
            if chunk.choices and chunk.choices[0].delta and chunk.choices[0].delta.content:
                yield chunk.choices[0].delta.content
    except Exception as e:
        yield f"❌ **API Error**:\n```\n{str(e)}\n```"

# ----------------- CHAT INPUT & EXECUTION -----------------
user_input = st.chat_input("Type your question or message here...")

if user_input:
    # Append user message
    st.session_state.messages.append({"role": "user", "content": user_input})
    with st.chat_message("user"):
        st.markdown(user_input)

    # Stream assistant response
    with st.chat_message("assistant"):
        response_placeholder = st.empty()
        full_response = ""
        
        if provider == "Hugging Face Inference API":
            generator = stream_hf_response(
                st.session_state.messages,
                token=api_key,
                model=model_name,
                sys_prompt=system_prompt,
                temp=temperature,
                max_toks=max_tokens,
                p=top_p
            )
        else:
            generator = stream_openai_response(
                st.session_state.messages,
                key=api_key,
                base_url=custom_base_url,
                model=model_name,
                sys_prompt=system_prompt,
                temp=temperature,
                max_toks=max_tokens,
                p=top_p
            )
        
        for chunk in generator:
            full_response += chunk
            response_placeholder.markdown(full_response + "▌")
            
        response_placeholder.markdown(full_response)
        st.session_state.messages.append({"role": "assistant", "content": full_response})
