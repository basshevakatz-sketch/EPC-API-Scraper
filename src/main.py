# 1. THE TOOLS
from fastapi import FastAPI
import pandas as pd
import os
import httpx
import asyncio

# 2. THE APP
app = FastAPI()
MY_TOKEN = os.getenv("EPC_API_TOKEN")

# 3. THE ENDPOINT
@app.get("/enrich")
async def enrich_excel():
    input_file = "EPC Reg.xlsx"
    output_file = "EPC Reg Enriched.xlsx"

    if not os.path.exists(input_file):
        return {"error": f"File '{input_file}' not found."}
 
    df = pd.read_excel(input_file)

    # 6. SMART COLUMN FINDING
    address_col = next((c for c in df.columns if 'address' in str(c).lower()), None)
    postcode_col = next((c for c in df.columns if 'post' in str(c).lower()), None)
 
    if not postcode_col or not address_col:
        return {"error": "Required columns 'Address' or 'Postcode' not found."}
                        
    # 7. PREPARING COLUMNS
    df['Matched API Address'] = ""
    df['Property Type'] = ""
    df['Energy Rating'] = ""
    df['Property Type Detail'] = ""
    
    # 8a. THE PRECISION MATCHER (Strict word-by-word check)
    async def get_epc_data(client, postcode, target_address, headers, search_type="domestic"):
        url = f"https://epc.opendatacommunities.org/api/v1/{search_type}/search?postcode={postcode}"
        
        # 1. Clean Excel target: Remove commas and split into a clean list of words
        # "31, Myrtle Grove" becomes ['31', 'MYRTLE', 'GROVE']
        target_words = str(target_address).upper().replace(",", " ").split()
        if not target_words:
            return None, None
            
        try:
            response = await client.get(url, headers=headers)
            if response.status_code == 200:
                data = response.json()
                rows = data.get('rows', [])
                
                for r in rows:
                    # 2. Clean API address the same way
                    api_addr_raw = str(r.get('address', '')).upper().replace(",", " ")
                    api_words = api_addr_raw.split()
                    
                    # 3. STRICT MATCH CHECK:
                    # A: The house number (target_words[0]) must be an EXACT word in the API list.
                    # B: The street name (target_words[1]) must also be in the API address.
                    if target_words[0] in api_words:
                        # Check for street name (e.g., MYRTLE) to be sure
                        if len(target_words) > 1 and target_words[1] in api_words:
                            return r, search_type
                            
            return None, None
        except Exception:
            return None, None

    # 8b. THE MAIN LOOP (Ensure this is directly below 8a)
    headers = {"Authorization": f"Basic {MY_TOKEN}", "Accept": "application/json"}

    async with httpx.AsyncClient() as client:
        for index, row in df.iterrows():
            curr_postcode = str(row[postcode_col]).strip().upper()
            curr_addr = str(row[address_col]).strip()
            
            # Step 1: Search Domestic
            match, sector = await get_epc_data(client, curr_postcode, curr_addr, headers, "domestic")
            
            # Step 2: Search Commercial if Domestic failed
            if not match:
                await asyncio.sleep(0.05)
                match, sector = await get_epc_data(client, curr_postcode, curr_addr, headers, "non-domestic")
            
            # Step 3: Fill the spreadsheet
            if match:
                df.at[index, 'Occupancy'] = "Commercial" if sector == "non-domestic" else "Domestic"
                df.at[index, 'Matched API Address'] = match.get('address')
                df.at[index, 'Energy Rating'] = match.get('current-energy-rating')
                df.at[index, 'Property Type'] = match.get('property-type')
                df.at[index, 'Property Type Detail'] = match.get('built-form')
                long_year_built = match.get('construction-age-band')
                df.at[index, 'Year Built'] = str(long_year_built).split(':')[-1].strip()
                df.at[index, 'Roof Construction'] =str(match.get('roof-description')).split(',')[0].strip()
            
                #We compare the start of the API address with the start of THE API Address to see if a manual check is required
                api_addr = str(match.get('address', '')).replace(",", "").strip().upper()
                excel_addr = str(curr_addr).replace(",", "").strip().upper()

                if api_addr.startswith(excel_addr):
                    df.at[index, 'Manual Check Required'] = "No"
                else:
                    df.at[index, 'Manual Check Required'] = "Yes - Start Mismatch"
                
                print(f"✅ Row {index}: Found {curr_addr}")
            else:
                print(f"⚠️ Row {index}: No match found for {curr_addr}")
                df.at[index, 'Manual Check Required'] = "Yes - No Match Found"
            
            await asyncio.sleep(0.2) # Safety delay

    # 9. EXPORTING
    df.to_excel(output_file, index=False)                

    return {
        "status": "Success",
        "file_created": output_file,
        "rows_processed": len(df)
    }
