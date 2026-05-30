import { useEffect, useMemo, useState } from "react";

export default function App() {
  const [todos, setTodos] = useState([]);
  const [title, setTitle] = useState("");
  const [image, setImage] = useState(null);
  const [loading, setLoading] = useState(false);
  const [message, setMessage] = useState("");

  const completedCount = useMemo(() => todos.length, [todos]);

  async function loadTodos() {
    const response = await fetch("/api/todos");
    if (!response.ok) throw new Error("讀取 Todo 清單失敗");
    setTodos(await response.json());
  }

  useEffect(() => {
    loadTodos().catch((error) => setMessage(error.message));
  }, []);

  async function submitTodo(event) {
    event.preventDefault();
    if (!title.trim() || !image) {
      setMessage("請輸入標題並選擇一張圖片。");
      return;
    }

    const formData = new FormData();
    formData.append("title", title.trim());
    formData.append("image", image);

    setLoading(true);
    setMessage("");
    try {
      const response = await fetch("/api/todos", {
        method: "POST",
        body: formData,
      });
      if (!response.ok) {
        const data = await response.json();
        throw new Error(data.detail || "新增 Todo 失敗");
      }
      setTitle("");
      setImage(null);
      event.currentTarget.reset();
      await loadTodos();
      setMessage("Todo 已寫入業務 DB，圖片已上傳到地端 MinIO。");
    } catch (error) {
      setMessage(error.message);
    } finally {
      setLoading(false);
    }
  }

  return (
    <main className="app-shell">
      <section className="topbar">
        <div>
          <p className="eyebrow">Data Plane Demo</p>
          <h1>TodoList 業務網頁</h1>
        </div>
        <div className="counter">
          <span>{completedCount}</span>
          <small>items</small>
        </div>
      </section>

      <section className="workspace">
        <form className="composer" onSubmit={submitTodo}>
          <label>
            <span>待辦事項標題</span>
            <input value={title} onChange={(event) => setTitle(event.target.value)} placeholder="例如：驗證 MinIO 圖片上傳" />
          </label>
          <label>
            <span>附加圖片</span>
            <input type="file" accept="image/*" onChange={(event) => setImage(event.target.files?.[0] ?? null)} />
          </label>
          <button disabled={loading}>{loading ? "新增中" : "新增 Todo"}</button>
          <p className="message">{message}</p>
        </form>

        <div className="todo-grid">
          {todos.length === 0 ? (
            <div className="empty-state">尚無 Todo，新增第一筆資料完成閉環展示。</div>
          ) : (
            todos.map((todo) => (
              <article className="todo-card" key={todo.id}>
                <img src={todo.image_url} alt={todo.title} />
                <div>
                  <h2>{todo.title}</h2>
                  <p>{new Date(todo.created_at).toLocaleString("zh-TW")}</p>
                </div>
              </article>
            ))
          )}
        </div>
      </section>
    </main>
  );
}
