import getpass, hashlib, secrets, os
import psycopg
with psycopg.connect(os.environ["DATABASE_URL"]) as c:
    p=int(input("Person ID: "))
    u=input("Login: ")
    password=getpass.getpass("Password: ")
    if len(password)<12: raise ValueError("Use at least 12 characters")
    salt=secrets.token_bytes(16)
    digest=hashlib.scrypt(password.encode(),salt=salt,n=16384,r=8,p=1).hex()
    c.execute("INSERT INTO accounts(person_id,username,salt,password_hash) VALUES(%s,%s,%s,%s) ON CONFLICT(person_id) DO UPDATE SET username=excluded.username,salt=excluded.salt,password_hash=excluded.password_hash",(p,u,salt.hex(),digest))
    c.execute("DELETE FROM sessions WHERE person_id=%s",(p,))
