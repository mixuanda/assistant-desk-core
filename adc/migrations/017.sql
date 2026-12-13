-- An integration can explicitly name the final recorded text as its product.
-- Historical submissions still require the original worker-supplied reference.
ALTER TABLE tasks ADD COLUMN text_artifact INTEGER NOT NULL DEFAULT 0 CHECK(text_artifact IN (0,1) AND (text_artifact=0 OR composite=1));
PRAGMA user_version=17;
