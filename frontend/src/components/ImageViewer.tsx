import { useEffect, useState } from "react";

interface ImageViewerProps {
  fileId: string;
}

export function ImageViewer({ fileId }: ImageViewerProps) {
  const [activeTab, setActiveTab] = useState<"preview" | "structure">("preview");
  const [objectUrl, setObjectUrl] = useState<string>("");

  useEffect(() => {
    let url = "";
    fetch(`/api/file/${fileId}/raw`)
      .then(async (res) => {
        if (res.ok) {
          const blob = await res.blob();
          url = URL.createObjectURL(blob);
          setObjectUrl(url);
        }
      })
      .catch(() => {
        // 忽略加载失败
      });

    return () => {
      if (url) URL.revokeObjectURL(url);
    };
  }, [fileId]);

  return (
    <div className="border rounded-lg flex flex-col flex-1 min-h-0">
      <div className="flex items-center border-b px-1">
        <button
          className={`px-3 py-1.5 text-sm font-medium border-b-2 -mb-[1px] ${
            activeTab === "preview"
              ? "border-foreground"
              : "border-transparent text-muted-foreground"
          }`}
          onClick={() => setActiveTab("preview")}
        >
          预览
        </button>
        <button
          className={`px-3 py-1.5 text-sm font-medium border-b-2 -mb-[1px] ${
            activeTab === "structure"
              ? "border-foreground"
              : "border-transparent text-muted-foreground"
          }`}
          onClick={() => setActiveTab("structure")}
        >
          结构
        </button>
      </div>

      <div className="flex-1 min-h-0 overflow-auto flex items-center justify-center bg-muted/10">
        {activeTab === "preview" && (
          <div className="w-full h-full flex items-center justify-center p-2">
            {objectUrl ? (
              <img
                src={objectUrl}
                alt="Image preview"
                className="object-contain max-w-full max-h-full"
              />
            ) : (
              <p className="text-sm text-muted-foreground">无法加载图片</p>
            )}
          </div>
        )}

        {activeTab === "structure" && (
          <div className="w-full h-full flex items-center justify-center">
            <p className="text-sm text-muted-foreground">结构视图（待实现）</p>
          </div>
        )}
      </div>
    </div>
  );
}
