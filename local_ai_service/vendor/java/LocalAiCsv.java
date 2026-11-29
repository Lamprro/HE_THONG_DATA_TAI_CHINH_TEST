package com.hethongdata.taichinh.service.localai;
import java.nio.file.*;
import java.nio.charset.StandardCharsets;
import java.io.*;
import java.util.*;

/** Small strict reader for frozen training CSV evidence, not external provider ingestion. */
public final class LocalAiCsv {
  public static List<Map<String,String>> read(Path path)throws IOException {
    var lines=new ArrayList<List<String>>();var cells=new ArrayList<String>();var value=new StringBuilder();boolean quoted=false;
    try(var reader=new PushbackReader(Files.newBufferedReader(path,StandardCharsets.UTF_8),1)) {
      for(int n;(n=reader.read())!=-1;){char c=(char)n;
        if(c=='"'){if(quoted){int next=reader.read();if(next=='"')value.append('"');else {quoted=false;if(next!=-1)reader.unread(next);}}else quoted=true;}
        else if(c==','&&!quoted){cells.add(value.toString());value.setLength(0);}
        else if((c=='\n'||c=='\r')&&!quoted){if(c=='\r'){int next=reader.read();if(next!='\n'&&next!=-1)reader.unread(next);}cells.add(value.toString());value.setLength(0);if(!cells.stream().allMatch(String::isEmpty))lines.add(cells);cells=new ArrayList<>();}
        else value.append(c);
      }
    }
    if(quoted)throw new IllegalArgumentException("UNCLOSED_CSV_QUOTE");if(!value.isEmpty()||!cells.isEmpty()){cells.add(value.toString());lines.add(cells);}
    var result=new ArrayList<Map<String,String>>();if(lines.isEmpty())return result;var header=lines.removeFirst();if(new HashSet<>(header).size()!=header.size())throw new IllegalArgumentException("DUPLICATE_CSV_HEADER");
    for(var line:lines){if(line.size()!=header.size())throw new IllegalArgumentException("CSV_WIDTH_MISMATCH");var r=new LinkedHashMap<String,String>();for(int i=0;i<header.size();i++)r.put(header.get(i),line.get(i));result.add(r);}return result;
  }
}
