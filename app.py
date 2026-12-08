import os
from flask import Flask, render_template, request, redirect, url_for, session, flash, jsonify
from pymongo import MongoClient
from werkzeug.security import generate_password_hash, check_password_hash
import cloudinary
import cloudinary.uploader
from google import genai
from dotenv import load_dotenv
from bson.objectid import ObjectId
# .env file se saari secret keys load karein
load_dotenv()

app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY", "fallback_secret_key")

# 1. MongoDB Connection
client = MongoClient(os.getenv("MONGO_URI"))
db = client["ai_shopping_db"]
users_col = db["users"]
products_col = db["products"]

# 2. Cloudinary Configuration
cloudinary.config(
    cloud_name=os.getenv("CLOUDINARY_CLOUD_NAME"),
    api_key=os.getenv("CLOUDINARY_API_KEY"),
    api_secret=os.getenv("CLOUDINARY_API_SECRET")
)

# 3. Gemini AI Client
gemini_client = genai.Client(api_key=os.getenv("GEMINI_API_KEY"))

# --- ROUTES ---

# Home Page (Multi-Category Products)
@app.route("/")
def index():
    category = request.args.get("category", "All")
    if category == "All":
        products = list(products_col.find())
    else:
        products = list(products_col.find({"category": category}))
    return render_template("index.html", products=products, selected_category=category)


# User Register (Signup)
@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name = request.form.get("name")
        email = request.form.get("email")
        password = request.form.get("password")

        if users_col.find_one({"email": email}):
            flash("Yeh email pehle se registered hai! Login karein.", "danger")
            return redirect(url_for("login"))

        hashed_password = generate_password_hash(password)
        users_col.insert_one({
            "name": name,
            "email": email,
            "password": hashed_password
        })
        flash("Account ban gaya! Ab login karein.", "success")
        return redirect(url_for("login"))

    return render_template("register.html")


# User Login
@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email")
        password = request.form.get("password")

        user = users_col.find_one({"email": email})
        if user and check_password_hash(user["password"], password):
            session["user_name"] = user["name"]
            session["user_email"] = user["email"]
            flash(f"Welcome back, {user['name']}!", "success")
            return redirect(url_for("index"))
        else:
            flash("Email ya password galat hai!", "danger")

    return render_template("login.html")


# User Logout
@app.route("/logout")
def logout():
    session.clear()
    flash("Aap successfully logout ho gaye hain.", "info")
    return redirect(url_for("index"))


# Add Product + Upload Image to Cloudinary
@app.route("/add_product", methods=["POST"])
def add_product():
    if "user_email" not in session:
        flash("Product add karne ke liye pehle login karein!", "warning")
        return redirect(url_for("login"))

    name = request.form.get("name")
    price = request.form.get("price")
    category = request.form.get("category")
    description = request.form.get("description")
    image_file = request.files.get("image")

    image_url = "https://via.placeholder.com/300"
    if image_file and image_file.filename != "":
        upload_result = cloudinary.uploader.upload(image_file)
        image_url = upload_result["secure_url"]

    products_col.insert_one({
        "name": name,
        "price": float(price),
        "category": category,
        "description": description,
        "image_url": image_url
    })
    flash("Product successfully add ho gaya!", "success")
    return redirect(url_for("index"))


# Gemini AI Shopping Assistant Chatbot API
@app.route("/chat", methods=["POST"])
def chat():
    user_message = request.json.get("message", "")
    if not user_message:
        return jsonify({"reply": "Kuch poochiye, main aapki shopping mein madad karne ke liye ready hoon!"})

    # Database se current products nikal kar AI ko context dena
    products = list(products_col.find({}, {"_id": 0, "name": 1, "price": 1, "category": 1, "description": 1}))
    product_list = "\n".join([f"- {p['name']} (Category: {p['category']}, Price: ₹{p['price']}): {p['description']}" for p in products])

    prompt = f"""
    You are a friendly AI Shopping Assistant for an Indian multi-category online store.
    Here are the products currently available in our store:
    {product_list if product_list else "No products added yet."}

    Customer asks: {user_message}
    Reply concisely in simple Hinglish/English, recommending matching products from our store if available.
    """

    try:
        response = gemini_client.models.generate_content(
            model="gemini-3.5-flash-lite",
            contents=prompt
        )
        return jsonify({"reply": response.text})
    except Exception as e:
        return jsonify({"reply": f"AI abhi busy hai, thodi der baad try karein. (Error: {str(e)})"})

# ================= ADMIN PANEL ROUTES =================

@app.route("/admin-login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        username = request.form.get("username")
        password = request.form.get("password")

        admin_user = os.getenv("ADMIN_USERNAME", "admin")
        admin_pass = os.getenv("ADMIN_PASSWORD", "admin123")

        if username == admin_user and password == admin_pass:
            session["is_admin"] = True
            return redirect(url_for("admin_dashboard"))
        else:
            return render_template("admin_login.html", error="Galat Username ya Password!")

    return render_template("admin_login.html")


@app.route("/admin", methods=["GET", "POST"])
def admin_dashboard():
    if not session.get("is_admin"):
        return redirect(url_for("admin_login"))

    if request.method == "POST":
        name = request.form.get("name")
        price = float(request.form.get("price"))
        category = request.form.get("category")
        description = request.form.get("description")
        image_file = request.files.get("image")

        image_url = ""
        if image_file and image_file.filename != "":
            upload_result = cloudinary.uploader.upload(image_file)
            image_url = upload_result["secure_url"]

        products_col.insert_one({
            "name": name,
            "price": price,
            "category": category,
            "description": description,
            "image_url": image_url
        })
        return redirect(url_for("admin_dashboard"))

    all_products = list(products_col.find())
    return render_template("admin_dashboard.html", products=all_products)


@app.route("/admin/update-photo/<product_id>", methods=["POST"])
def update_product_photo(product_id):
    if not session.get("is_admin"):
        return redirect(url_for("admin_login"))

    image_file = request.files.get("image")
    if image_file and image_file.filename != "":
        upload_result = cloudinary.uploader.upload(image_file)
        new_url = upload_result["secure_url"]
        products_col.update_one(
            {"_id": ObjectId(product_id)},
            {"$set": {"image_url": new_url}}
        )
    return redirect(url_for("admin_dashboard"))


@app.route("/admin/delete/<product_id>", methods=["POST"])
def delete_product(product_id):
    if not session.get("is_admin"):
        return redirect(url_for("admin_login"))

    products_col.delete_one({"_id": ObjectId(product_id)})
    return redirect(url_for("admin_dashboard"))


@app.route("/admin-logout")
def admin_logout():
    session.pop("is_admin", None)
    return redirect(url_for("index"))
if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=True)